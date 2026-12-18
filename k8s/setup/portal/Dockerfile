FROM golang:1.22-alpine AS builder
WORKDIR /app
COPY go.mod ./
COPY . ./
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-w -s" -o /valinor-portal .

FROM gcr.io/distroless/static-debian12:nonroot
WORKDIR /
COPY --from=builder /valinor-portal /valinor-portal
USER 65532:65532
EXPOSE 7007
ENTRYPOINT ["/valinor-portal"]
