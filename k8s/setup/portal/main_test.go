package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

func fixedNow() time.Time {
	return time.Date(2026, 9, 6, 10, 0, 0, 0, time.UTC)
}

func fixedSuffix() string { return "deadbeef" }

func TestProvisionIntegratesGrant(t *testing.T) {
	var gotGrant map[string]string
	grantSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/grant" || r.Method != http.MethodPost {
			http.Error(w, "not found", http.StatusNotFound)
			return
		}
		_ = json.NewDecoder(r.Body).Decode(&gotGrant)
		writeJSON(w, http.StatusOK, GrantResult{Username: "dev", ExpiresAt: "2026-09-06T11:00:00Z"})
	}))
	defer grantSrv.Close()

	p := NewPortal(PortalConfig{
		ArgoCDURL:  "http://localhost:8080",
		GrafanaURL: "http://localhost:3000",
		Granter:    &HTTPGrantClient{BaseURL: grantSrv.URL, Client: grantSrv.Client()},
		Now:        fixedNow,
		Suffix:     fixedSuffix,
	})

	env, err := p.Provision(context.Background(), ProvisionRequest{
		Provider: "aws",
		Compute:  "kubernetes",
		APM:      "none",
		App:      "api",
		Email:    "dev@valinor.internal",
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if env.ID != "api-deadbeef" || env.Namespace != "ephemeral-api-deadbeef" || !env.Provisioned {
		t.Fatalf("unexpected env: %+v", env)
	}
	if gotGrant["email"] != "dev@valinor.internal" || gotGrant["sessionId"] != "api-deadbeef" {
		t.Fatalf("unexpected grant payload: %+v", gotGrant)
	}
}

func TestValidationAndHTTPEndpoints(t *testing.T) {
	p := NewPortal(PortalConfig{Now: fixedNow, Suffix: fixedSuffix})
	srv := httptest.NewServer(p.Routes())
	defer srv.Close()

	// Healthz
	resp, err := http.Get(srv.URL + "/healthz")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("healthz failed: %v", err)
	}
	_ = resp.Body.Close()

	// Catalog
	resp, err = http.Get(srv.URL + "/api/catalog")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("catalog failed: %v", err)
	}
	var items []CatalogItem
	if err := json.NewDecoder(resp.Body).Decode(&items); err != nil || len(items) != 3 {
		t.Fatalf("expected 3 catalog items, got %d (err=%v)", len(items), err)
	}
	_ = resp.Body.Close()

	// Serverless with non-none APM rejected
	body := bytes.NewBufferString(`{"provider":"gcp","compute":"serverless","apm":"datadog","app":"worker","email":"dev@valinor.internal"}`)
	resp, err = http.Post(srv.URL+"/api/environments", "application/json", body)
	if err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for serverless+apm, got %d (err=%v)", resp.StatusCode, err)
	}
	_ = resp.Body.Close()

	// XSS escaping on form error
	form := url.Values{
		"provider": {"aws"},
		"compute":  {"kubernetes"},
		"apm":      {"none"},
		"app":      {"api"},
		"email":    {"<script>@evil.com"},
	}
	resp, err = http.PostForm(srv.URL+"/provision", form)
	if err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid email form, got %d (err=%v)", resp.StatusCode, err)
	}
	var buf bytes.Buffer
	_, _ = buf.ReadFrom(resp.Body)
	_ = resp.Body.Close()
	if strings.Contains(buf.String(), "<script>") {
		t.Fatal("HTML response did not escape script tag")
	}
	if resp.Header.Get("X-Frame-Options") != "DENY" || resp.Header.Get("X-Content-Type-Options") != "nosniff" {
		t.Fatalf("missing security headers: %+v", resp.Header)
	}
}

func TestAuthCSRFAndRateLimit(t *testing.T) {
	oidcSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer valid-jwt" {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"email": "dev@valinor.internal"})
	}))
	defer oidcSrv.Close()

	p := NewPortal(PortalConfig{
		Auth:            &OIDCUserInfoAuth{UserInfoURL: oidcSrv.URL, Client: oidcSrv.Client()},
		RateLimitPerMin: 2,
		Now:             fixedNow,
		Suffix:          fixedSuffix,
	})
	srv := httptest.NewServer(p.Routes())
	defer srv.Close()

	// Unauthenticated API GET/POST must return 401
	resp, err := http.Get(srv.URL + "/api/environments")
	if err != nil || resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("expected 401 for unauthenticated GET /api/environments, got %d (err=%v)", resp.StatusCode, err)
	}
	_ = resp.Body.Close()

	// Authenticated POST succeeds until rate limit is hit (limit=2 -> 3rd returns 429)
	for i := 1; i <= 3; i++ {
		req, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/environments", bytes.NewBufferString(
			`{"provider":"aws","compute":"kubernetes","apm":"none","app":"api","email":"dev@valinor.internal"}`,
		))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer valid-jwt")
		r, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("request %d failed: %v", i, err)
		}
		_ = r.Body.Close()
		want := http.StatusCreated
		if i == 3 {
			want = http.StatusTooManyRequests
		}
		if r.StatusCode != want {
			t.Fatalf("request %d status = %d, want %d", i, r.StatusCode, want)
		}
	}

	// Cross-origin form POST blocked with 403 (CSRF)
	form := url.Values{"provider": {"aws"}, "compute": {"kubernetes"}, "apm": {"none"}, "app": {"api"}, "email": {"dev@valinor.internal"}}
	csrfReq, _ := http.NewRequest(http.MethodPost, srv.URL+"/provision", strings.NewReader(form.Encode()))
	csrfReq.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	csrfReq.Header.Set("Origin", "https://evil.example")
	csrfResp, err := http.DefaultClient.Do(csrfReq)
	if err != nil || csrfResp.StatusCode != http.StatusForbidden {
		t.Fatalf("expected 403 for cross-origin POST /provision, got %d (err=%v)", csrfResp.StatusCode, err)
	}
	_ = csrfResp.Body.Close()
}

func TestBoundedEnvsSlice(t *testing.T) {
	p := NewPortal(PortalConfig{Now: fixedNow, Suffix: fixedSuffix})
	for i := 0; i < maxStoredEnvs+15; i++ {
		if _, err := p.Provision(context.Background(), ProvisionRequest{
			Provider: "aws", Compute: "kubernetes", APM: "none", App: "api", Email: "dev@valinor.internal",
		}); err != nil {
			t.Fatalf("provision %d failed: %v", i, err)
		}
	}
	if got := len(p.ListEnvironments()); got != maxStoredEnvs {
		t.Fatalf("stored envs = %d, want %d", got, maxStoredEnvs)
	}
}
