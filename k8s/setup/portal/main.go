package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

// shortcut: in-memory recent-requests list (bounded to maxStoredEnvs); source of truth for spokes is GitOps repo.
// shortcut: auth middleware is optional in local profile unless VALINOR_REQUIRE_AUTH=true or OIDC/API token is configured.

const (
	ttlMinutes        = 60
	ephemeralEnvLabel = "ephemeral-demo"
	maxBodyBytes      = 1 << 20
	maxStoredEnvs     = 100
	defaultRateLimit  = 20
	csrfCookieName    = "valinor_csrf"
)

var (
	emailRegex = regexp.MustCompile(`^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$`)

	validProviders = map[string]bool{"aws": true, "gcp": true, "azure": true, "oci": true}
	validComputes  = map[string]bool{"kubernetes": true, "serverless": true}
	validAPMs      = map[string]bool{"none": true, "datadog": true, "dynatrace": true, "newrelic": true, "native": true}
	validApps      = map[string]bool{"api": true, "frontend": true, "worker": true}

	appRepoURLs = map[string]string{
		"api":      "https://github.com/valinor-platform/valinor-api",
		"frontend": "https://gitlab.com/valinor-platform/valinor-frontend",
		"worker":   "https://bitbucket.org/valinor-platform/valinor-worker",
	}
)

type HTTPStatusError struct {
	Code int
	Msg  string
}

func (e *HTTPStatusError) Error() string { return e.Msg }

type CatalogItem struct {
	Name        string   `json:"name"`
	Title       string   `json:"title"`
	Description string   `json:"description"`
	Type        string   `json:"type"`
	Owner       string   `json:"owner"`
	RepoURL     string   `json:"repoUrl"`
	Tags        []string `json:"tags"`
}

type ProvisionRequest struct {
	Provider string `json:"provider"`
	Compute  string `json:"compute"`
	APM      string `json:"apm"`
	App      string `json:"app"`
	Email    string `json:"email"`
}

// SpokeInstance matches the JSON schema read by k8s/gitops/spokes/applicationset.yaml.
type SpokeInstance struct {
	ID          string `json:"id"`
	Provider    string `json:"provider"`
	Compute     string `json:"compute"`
	APM         string `json:"apm"`
	App         string `json:"app"`
	OwnerEmail  string `json:"ownerEmail"`
	CreatedAt   string `json:"createdAt"`
	TTLMinutes  string `json:"ttlMinutes"`
	Environment string `json:"environment"`
}

type ProvisionedEnv struct {
	SpokeInstance
	Namespace   string `json:"namespace"`
	Username    string `json:"username,omitempty"`
	ExpiresAt   string `json:"expiresAt"`
	ArgoCDURL   string `json:"argocdUrl"`
	GrafanaURL  string `json:"grafanaUrl"`
	RepoURL     string `json:"repoUrl"`
	Provisioned bool   `json:"provisioned"`
}

type GrantResult struct {
	Username  string `json:"username"`
	ExpiresAt string `json:"expiresAt"`
}

type GrantClient interface {
	Grant(ctx context.Context, email, sessionID string) (GrantResult, error)
}

// Authenticator validates caller identity for protected endpoints.
type Authenticator interface {
	Authenticate(r *http.Request) (principal string, ok bool)
}

// StaticTokenAuth validates Authorization: Bearer <token> in constant time.
type StaticTokenAuth struct {
	Token string
}

func (a *StaticTokenAuth) Authenticate(r *http.Request) (string, bool) {
	raw := strings.TrimSpace(r.Header.Get("Authorization"))
	if !strings.HasPrefix(raw, "Bearer ") || a.Token == "" {
		return "", false
	}
	got := strings.TrimSpace(strings.TrimPrefix(raw, "Bearer "))
	if subtle.ConstantTimeCompare([]byte(got), []byte(a.Token)) != 1 {
		return "", false
	}
	return "api-token", true
}

// OIDCUserInfoAuth validates Authorization: Bearer <jwt> against an OIDC UserInfo endpoint.
type OIDCUserInfoAuth struct {
	UserInfoURL string
	Client      *http.Client
}

func (a *OIDCUserInfoAuth) Authenticate(r *http.Request) (string, bool) {
	raw := strings.TrimSpace(r.Header.Get("Authorization"))
	if !strings.HasPrefix(raw, "Bearer ") || a.UserInfoURL == "" {
		return "", false
	}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, a.UserInfoURL, nil)
	if err != nil {
		return "", false
	}
	req.Header.Set("Authorization", raw)
	req.Header.Set("Accept", "application/json")
	client := a.Client
	if client == nil {
		client = http.DefaultClient
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", false
	}
	var claims struct {
		Email             string `json:"email"`
		PreferredUsername string `json:"preferred_username"`
		Sub               string `json:"sub"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 8192)).Decode(&claims); err != nil {
		return "", false
	}
	if claims.Email != "" {
		return claims.Email, true
	}
	if claims.PreferredUsername != "" {
		return claims.PreferredUsername, true
	}
	return claims.Sub, claims.Sub != ""
}

type ipRateLimiter struct {
	limit  int
	window time.Duration
	now    func() time.Time
	mu     sync.Mutex
	hits   map[string][]time.Time
}

func newIPRateLimiter(limit int, window time.Duration, now func() time.Time) *ipRateLimiter {
	return &ipRateLimiter{
		limit:  limit,
		window: window,
		now:    now,
		hits:   make(map[string][]time.Time),
	}
}

func (rl *ipRateLimiter) Allow(key string) bool {
	if rl == nil || rl.limit <= 0 {
		return true
	}
	now := rl.now()
	cutoff := now.Add(-rl.window)
	rl.mu.Lock()
	defer rl.mu.Unlock()

	kept := rl.hits[key][:0]
	for _, ts := range rl.hits[key] {
		if ts.After(cutoff) {
			kept = append(kept, ts)
		}
	}
	if len(kept) >= rl.limit {
		rl.hits[key] = kept
		return false
	}
	rl.hits[key] = append(kept, now)
	return true
}

type PortalConfig struct {
	ArgoCDURL       string
	GrafanaURL      string
	Granter         GrantClient
	Auth            Authenticator
	RateLimitPerMin int
	Now             func() time.Time
	Suffix          func() string
}

type Portal struct {
	catalog    []CatalogItem
	argocdURL  string
	grafanaURL string
	granter    GrantClient
	auth       Authenticator
	limiter    *ipRateLimiter
	now        func() time.Time
	suffix     func() string

	mu   sync.RWMutex
	envs []ProvisionedEnv
}

func defaultCatalog() []CatalogItem {
	return []CatalogItem{
		{
			Name:        "valinor-api",
			Title:       "Valinor Demo API",
			Description: "Minimalist Go REST API service with graceful shutdown and health probes (GitHub Actions CI/CD).",
			Type:        "service",
			Owner:       "platform-team",
			RepoURL:     appRepoURLs["api"],
			Tags:        []string{"golang", "rest", "github-actions", "pss-restricted"},
		},
		{
			Name:        "valinor-frontend",
			Title:       "Valinor Demo Frontend",
			Description: "Minimalist Next.js web application for Valinor Platform (GitLab CI/CD).",
			Type:        "website",
			Owner:       "platform-team",
			RepoURL:     appRepoURLs["frontend"],
			Tags:        []string{"nodejs", "nextjs", "gitlab-ci", "pss-restricted"},
		},
		{
			Name:        "valinor-worker",
			Title:       "Valinor Demo Worker",
			Description: "Asynchronous Python task worker consuming queues via Redis (Bitbucket Pipelines).",
			Type:        "service",
			Owner:       "platform-team",
			RepoURL:     appRepoURLs["worker"],
			Tags:        []string{"python", "worker", "redis", "bitbucket-pipelines", "pss-restricted"},
		},
	}
}

func randomSuffix() string {
	b := make([]byte, 4)
	if _, err := rand.Read(b); err != nil {
		return fmt.Sprintf("%08x", time.Now().UnixNano()&0xffffffff)
	}
	return hex.EncodeToString(b)
}

func NewPortal(cfg PortalConfig) *Portal {
	if cfg.Now == nil {
		cfg.Now = func() time.Time { return time.Now().UTC() }
	}
	if cfg.Suffix == nil {
		cfg.Suffix = randomSuffix
	}
	if cfg.ArgoCDURL == "" {
		cfg.ArgoCDURL = "http://localhost:8080"
	}
	if cfg.GrafanaURL == "" {
		cfg.GrafanaURL = "http://localhost:3000"
	}
	rateLimit := cfg.RateLimitPerMin
	if rateLimit == 0 {
		rateLimit = defaultRateLimit
	}
	return &Portal{
		catalog:    defaultCatalog(),
		argocdURL:  strings.TrimRight(cfg.ArgoCDURL, "/"),
		grafanaURL: strings.TrimRight(cfg.GrafanaURL, "/"),
		granter:    cfg.Granter,
		auth:       cfg.Auth,
		limiter:    newIPRateLimiter(rateLimit, time.Minute, cfg.Now),
		now:        cfg.Now,
		suffix:     cfg.Suffix,
	}
}

func (r *ProvisionRequest) NormalizeAndValidate() error {
	r.Provider = strings.TrimSpace(strings.ToLower(r.Provider))
	r.Compute = strings.TrimSpace(strings.ToLower(r.Compute))
	r.APM = strings.TrimSpace(strings.ToLower(r.APM))
	if r.APM == "" {
		r.APM = "none"
	}
	r.App = strings.TrimSpace(strings.ToLower(r.App))
	r.Email = strings.TrimSpace(r.Email)

	if !validProviders[r.Provider] {
		return fmt.Errorf("invalid provider %q (allowed: aws, gcp, azure, oci)", r.Provider)
	}
	if !validComputes[r.Compute] {
		return fmt.Errorf("invalid compute %q (allowed: kubernetes, serverless)", r.Compute)
	}
	if !validAPMs[r.APM] {
		return fmt.Errorf("invalid apm %q (allowed: none, datadog, dynatrace, newrelic, native)", r.APM)
	}
	if r.Compute == "serverless" && r.APM != "none" {
		return errors.New(`apm must be "none" when compute is "serverless"`)
	}
	if !validApps[r.App] {
		return fmt.Errorf("invalid app %q (allowed: api, frontend, worker)", r.App)
	}
	if !emailRegex.MatchString(r.Email) {
		return fmt.Errorf("invalid email address %q", r.Email)
	}
	return nil
}

func (p *Portal) Provision(ctx context.Context, req ProvisionRequest) (ProvisionedEnv, error) {
	if err := req.NormalizeAndValidate(); err != nil {
		return ProvisionedEnv{}, &HTTPStatusError{Code: http.StatusBadRequest, Msg: err.Error()}
	}

	created := p.now().UTC()
	expires := created.Add(ttlMinutes * time.Minute)
	id := fmt.Sprintf("%s-%s", req.App, p.suffix())

	inst := SpokeInstance{
		ID:          id,
		Provider:    req.Provider,
		Compute:     req.Compute,
		APM:         req.APM,
		App:         req.App,
		OwnerEmail:  req.Email,
		CreatedAt:   created.Format(time.RFC3339),
		TTLMinutes:  "60",
		Environment: ephemeralEnvLabel,
	}

	var grantRes GrantResult
	if p.granter != nil {
		var err error
		grantRes, err = p.granter.Grant(ctx, req.Email, id)
		if err != nil {
			return ProvisionedEnv{}, err
		}
	}

	expiresAt := expires.Format(time.RFC3339)
	if grantRes.ExpiresAt != "" {
		expiresAt = grantRes.ExpiresAt
	}

	ns := "ephemeral-" + id
	env := ProvisionedEnv{
		SpokeInstance: inst,
		Namespace:     ns,
		Username:      grantRes.Username,
		ExpiresAt:     expiresAt,
		ArgoCDURL:     fmt.Sprintf("%s/applications/%s", p.argocdURL, id),
		GrafanaURL:    fmt.Sprintf("%s/d/valinor-ephemeral?var-namespace=%s", p.grafanaURL, ns),
		RepoURL:       appRepoURLs[req.App],
		Provisioned:   req.Compute == "kubernetes",
	}

	p.mu.Lock()
	p.envs = append([]ProvisionedEnv{env}, p.envs...)
	if len(p.envs) > maxStoredEnvs {
		p.envs = p.envs[:maxStoredEnvs]
	}
	p.mu.Unlock()
	return env, nil
}

func (p *Portal) ListEnvironments() []ProvisionedEnv {
	p.mu.RLock()
	defer p.mu.RUnlock()
	out := make([]ProvisionedEnv, len(p.envs))
	copy(out, p.envs)
	return out
}

// HTTPGrantClient calls valinor-keycloak-grant (POST /grant).
type HTTPGrantClient struct {
	BaseURL string
	Client  *http.Client
}

func (c *HTTPGrantClient) Grant(ctx context.Context, email, sessionID string) (GrantResult, error) {
	payload, _ := json.Marshal(map[string]string{"email": email, "sessionId": sessionID})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(c.BaseURL, "/")+"/grant", bytes.NewReader(payload))
	if err != nil {
		return GrantResult{}, &HTTPStatusError{Code: http.StatusBadGateway, Msg: "grant request build failed"}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")

	resp, err := c.Client.Do(req)
	if err != nil {
		return GrantResult{}, &HTTPStatusError{Code: http.StatusBadGateway, Msg: "keycloak grant service unreachable"}
	}
	defer resp.Body.Close()

	body, _ := io.ReadAll(io.LimitReader(resp.Body, 8192))
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		code := http.StatusBadGateway
		if resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusForbidden {
			code = resp.StatusCode
		}
		var errBody struct {
			Error string `json:"error"`
		}
		msg := fmt.Sprintf("keycloak grant rejected (%d)", resp.StatusCode)
		if json.Unmarshal(body, &errBody) == nil && errBody.Error != "" {
			msg = fmt.Sprintf("keycloak grant rejected (%d): %s", resp.StatusCode, errBody.Error)
		}
		return GrantResult{}, &HTTPStatusError{Code: code, Msg: msg}
	}

	var out GrantResult
	if err := json.Unmarshal(body, &out); err != nil || out.Username == "" || out.ExpiresAt == "" {
		return GrantResult{}, &HTTPStatusError{Code: http.StatusBadGateway, Msg: "invalid response from keycloak grant service"}
	}
	return out, nil
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func statusOf(err error) int {
	var se *HTTPStatusError
	if errors.As(err, &se) {
		return se.Code
	}
	return http.StatusInternalServerError
}

func randomToken() string {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return fmt.Sprintf("%016x", time.Now().UnixNano())
	}
	return hex.EncodeToString(b)
}

func clientIP(r *http.Request) string {
	if host, _, err := net.SplitHostPort(r.RemoteAddr); err == nil && host != "" {
		return host
	}
	return r.RemoteAddr
}

func isSameOriginRequest(r *http.Request) bool {
	if sfs := strings.ToLower(strings.TrimSpace(r.Header.Get("Sec-Fetch-Site"))); sfs != "" && sfs != "same-origin" && sfs != "none" {
		return false
	}
	if origin := strings.TrimSpace(r.Header.Get("Origin")); origin != "" {
		u, err := url.Parse(origin)
		if err != nil || !strings.EqualFold(u.Host, r.Host) {
			return false
		}
	}
	return true
}

func withSecurityHeaders(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Referrer-Policy", "strict-origin-when-cross-origin")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'")
		next.ServeHTTP(w, r)
	})
}

func (p *Portal) requireAuth(w http.ResponseWriter, r *http.Request, asJSON bool) bool {
	if p.auth == nil {
		return true
	}
	if _, ok := p.auth.Authenticate(r); ok {
		return true
	}
	w.Header().Set("WWW-Authenticate", `Bearer realm="valinor"`)
	if asJSON {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "authentication required"})
	} else {
		p.renderPage(w, r, http.StatusUnauthorized, "Autenticação obrigatória para provisionar ambientes.", "")
	}
	return false
}

func (p *Portal) checkRateLimit(w http.ResponseWriter, r *http.Request, asJSON bool) bool {
	if p.limiter.Allow(clientIP(r)) {
		return true
	}
	w.Header().Set("Retry-After", "60")
	if asJSON {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate limit exceeded"})
	} else {
		p.renderPage(w, r, http.StatusTooManyRequests, "Limite de requisições excedido. Tente novamente em 1 minuto.", "")
	}
	return false
}

func (p *Portal) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("GET /api/catalog", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, p.catalog)
	})
	mux.HandleFunc("GET /api/environments", func(w http.ResponseWriter, r *http.Request) {
		if !p.requireAuth(w, r, true) {
			return
		}
		writeJSON(w, http.StatusOK, p.ListEnvironments())
	})
	mux.HandleFunc("POST /api/environments", p.handleAPIProvision)
	mux.HandleFunc("GET /", p.handleIndex)
	mux.HandleFunc("POST /provision", p.handleFormProvision)
	return withSecurityHeaders(mux)
}

func (p *Portal) handleAPIProvision(w http.ResponseWriter, r *http.Request) {
	if !p.requireAuth(w, r, true) {
		return
	}
	if !p.checkRateLimit(w, r, true) {
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	var req ProvisionRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON body"})
		return
	}
	env, err := p.Provision(r.Context(), req)
	if err != nil {
		writeJSON(w, statusOf(err), map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusCreated, env)
}

func (p *Portal) handleIndex(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	p.renderPage(w, r, http.StatusOK, "", "")
}

func (p *Portal) handleFormProvision(w http.ResponseWriter, r *http.Request) {
	if !isSameOriginRequest(r) {
		p.renderPage(w, r, http.StatusForbidden, "Requisição cross-origin bloqueada (CSRF).", "")
		return
	}
	if !p.requireAuth(w, r, false) {
		return
	}
	if !p.checkRateLimit(w, r, false) {
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	if err := r.ParseForm(); err != nil {
		p.renderPage(w, r, http.StatusBadRequest, "Invalid form submission.", "")
		return
	}
	cookie, cookieErr := r.Cookie(csrfCookieName)
	formCSRF := r.FormValue("_csrf")
	if (cookieErr == nil && cookie.Value != "") || formCSRF != "" {
		if cookieErr != nil || subtle.ConstantTimeCompare([]byte(cookie.Value), []byte(formCSRF)) != 1 {
			p.renderPage(w, r, http.StatusForbidden, "Token CSRF inválido.", "")
			return
		}
	}
	req := ProvisionRequest{
		Provider: r.FormValue("provider"),
		Compute:  r.FormValue("compute"),
		APM:      r.FormValue("apm"),
		App:      r.FormValue("app"),
		Email:    r.FormValue("email"),
	}
	env, err := p.Provision(r.Context(), req)
	if err != nil {
		p.renderPage(w, r, statusOf(err), err.Error(), "")
		return
	}
	p.renderPage(w, r, http.StatusCreated, "", fmt.Sprintf("Ambiente %s provisionado (%s/%s) — expira em %s.", env.ID, env.Provider, env.App, env.ExpiresAt))
}

type pageData struct {
	Catalog   []CatalogItem
	Envs      []ProvisionedEnv
	Error     string
	Notice    string
	CSRFToken string
}

func (p *Portal) renderPage(w http.ResponseWriter, r *http.Request, status int, errMsg, notice string) {
	csrfTok := ""
	if c, err := r.Cookie(csrfCookieName); err == nil && c.Value != "" {
		csrfTok = c.Value
	} else {
		csrfTok = randomToken()
		http.SetCookie(w, &http.Cookie{
			Name:     csrfCookieName,
			Value:    csrfTok,
			Path:     "/",
			HttpOnly: true,
			SameSite: http.SameSiteLaxMode,
			Secure:   r.TLS != nil,
		})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	_ = pageTmpl.Execute(w, pageData{
		Catalog:   p.catalog,
		Envs:      p.ListEnvironments(),
		Error:     errMsg,
		Notice:    notice,
		CSRFToken: csrfTok,
	})
}

var pageTmpl = template.Must(template.New("portal").Parse(`<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Valinor Developer Portal</title>
  <style>
    :root { --bg:#0f172a; --card:#1e293b; --line:#334155; --txt:#f1f5f9; --muted:#94a3b8; --acc:#38bdf8; --ok:#22c55e; --err:#f87171; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,sans-serif; background:var(--bg); color:var(--txt); line-height:1.5; }
    main { max-width:980px; margin:0 auto; padding:24px 16px 48px; }
    header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--line); padding-bottom:16px; margin-bottom:24px; gap:12px; flex-wrap:wrap; }
    h1 { margin:0; font-size:1.4rem; }
    h2 { font-size:1.1rem; margin:28px 0 12px; }
    .badge { background:#0c4a6e; color:var(--acc); padding:4px 10px; border-radius:999px; font-size:.8rem; font-weight:600; }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:12px; }
    .card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:16px; }
    .muted { color:var(--muted); font-size:.9rem; }
    .tags { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px; }
    .tag { background:#0f172a; border:1px solid var(--line); border-radius:4px; padding:2px 6px; font-size:.75rem; color:var(--muted); }
    form { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; align-items:end; }
    label { display:flex; flex-direction:column; gap:4px; font-size:.85rem; color:var(--muted); }
    select, input, button { padding:8px 10px; border-radius:6px; border:1px solid var(--line); background:#0f172a; color:var(--txt); font:inherit; }
    button { background:var(--acc); color:#0f172a; font-weight:600; border:none; cursor:pointer; }
    .msg { padding:10px 14px; border-radius:6px; margin-bottom:16px; font-size:.9rem; }
    .msg.err { background:#450a0a; border:1px solid var(--err); color:#fecaca; }
    .msg.ok { background:#052e16; border:1px solid var(--ok); color:#bbf7d0; }
    table { width:100%; border-collapse:collapse; font-size:.88rem; }
    th, td { text-align:left; padding:8px; border-bottom:1px solid var(--line); }
    a { color:var(--acc); text-decoration:none; }
    a:hover { text-decoration:underline; }
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <h1>Valinor Developer Portal</h1>
        <div class="muted">Autosserviço multinuvem orientado a GitOps</div>
      </div>
      <span class="badge">FinOps TTL: 60 min</span>
    </header>

    {{if .Error}}<div class="msg err" role="alert">{{.Error}}</div>{{end}}
    {{if .Notice}}<div class="msg ok" role="status">{{.Notice}}</div>{{end}}

    <section class="card">
      <h2 style="margin-top:0">Provisionar Ambiente Efêmero</h2>
      <form method="post" action="/provision">
        <input type="hidden" name="_csrf" value="{{.CSRFToken}}">
        <label>Provider
          <select name="provider" required>
            <option value="aws">AWS</option>
            <option value="gcp">GCP</option>
            <option value="azure">Azure</option>
            <option value="oci">OCI</option>
          </select>
        </label>
        <label>Compute
          <select name="compute" required>
            <option value="kubernetes">Kubernetes</option>
            <option value="serverless">Serverless</option>
          </select>
        </label>
        <label>APM (none p/ serverless)
          <select name="apm" required>
            <option value="none">none</option>
            <option value="native">native</option>
            <option value="datadog">datadog</option>
            <option value="dynatrace">dynatrace</option>
            <option value="newrelic">newrelic</option>
          </select>
        </label>
        <label>Aplicação
          <select name="app" required>
            <option value="api">api (Go)</option>
            <option value="frontend">frontend (Next.js)</option>
            <option value="worker">worker (Python)</option>
          </select>
        </label>
        <label>E-mail do Solicitante
          <input type="email" name="email" placeholder="dev@valinor.internal" required>
        </label>
        <button type="submit">Provisionar</button>
      </form>
    </section>

    <h2>Catálogo de Software</h2>
    <div class="grid">
      {{range .Catalog}}
      <article class="card">
        <strong>{{.Title}}</strong> <span class="muted">({{.Type}})</span>
        <p class="muted">{{.Description}}</p>
        <a href="{{.RepoURL}}" target="_blank" rel="noopener">Repositório</a>
        <div class="tags">{{range .Tags}}<span class="tag">{{.}}</span>{{end}}</div>
      </article>
      {{end}}
    </div>

    <h2>Ambientes Efêmeros Ativos ({{len .Envs}})</h2>
    <div class="card">
      {{if .Envs}}
      <table>
        <thead><tr><th>ID</th><th>Alvo</th><th>Solicitante</th><th>Expira (UTC)</th><th>Links</th></tr></thead>
        <tbody>
          {{range .Envs}}
          <tr>
            <td><code>{{.ID}}</code></td>
            <td>{{.Provider}} / {{.Compute}} / {{.App}} (apm: {{.APM}})</td>
            <td>{{.OwnerEmail}}</td>
            <td>{{.ExpiresAt}}</td>
            <td><a href="{{.ArgoCDURL}}">Argo CD</a> · <a href="{{.GrafanaURL}}">Grafana</a> · <a href="{{.RepoURL}}">Repo</a></td>
          </tr>
          {{end}}
        </tbody>
      </table>
      {{else}}
      <div class="muted">Nenhum ambiente efêmero provisionado nesta sessão.</div>
      {{end}}
    </div>
  </main>
</body>
</html>
`))

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "7007"
	}

	httpClient := &http.Client{Timeout: 15 * time.Second}
	cfg := PortalConfig{
		ArgoCDURL:  os.Getenv("VALINOR_ARGOCD_URL"),
		GrafanaURL: os.Getenv("VALINOR_GRAFANA_URL"),
	}
	if grantURL := strings.TrimSpace(os.Getenv("VALINOR_GRANT_URL")); grantURL != "" {
		cfg.Granter = &HTTPGrantClient{BaseURL: grantURL, Client: httpClient}
	}
	if userInfoURL := strings.TrimSpace(os.Getenv("VALINOR_OIDC_USERINFO_URL")); userInfoURL != "" {
		cfg.Auth = &OIDCUserInfoAuth{UserInfoURL: userInfoURL, Client: httpClient}
	} else if apiToken := strings.TrimSpace(os.Getenv("VALINOR_API_TOKEN")); apiToken != "" {
		cfg.Auth = &StaticTokenAuth{Token: apiToken}
	}
	if strings.EqualFold(strings.TrimSpace(os.Getenv("VALINOR_REQUIRE_AUTH")), "true") && cfg.Auth == nil {
		log.Fatal("VALINOR_REQUIRE_AUTH=true requires VALINOR_OIDC_USERINFO_URL or VALINOR_API_TOKEN")
	}
	if rawRL := strings.TrimSpace(os.Getenv("VALINOR_RATE_LIMIT_PER_MIN")); rawRL != "" {
		if n, err := strconv.Atoi(rawRL); err == nil && n > 0 {
			cfg.RateLimitPerMin = n
		}
	}

	portal := NewPortal(cfg)
	server := &http.Server{
		Addr:              ":" + port,
		Handler:           portal.Routes(),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      20 * time.Second,
		IdleTimeout:       30 * time.Second,
	}

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)

	go func() {
		log.Printf("Starting valinor-portal on :%s", port)
		if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatalf("server error: %v", err)
		}
	}()

	<-stop
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := server.Shutdown(ctx); err != nil {
		log.Fatalf("shutdown failed: %v", err)
	}
}
