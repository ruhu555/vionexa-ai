# Production readiness checklist

## Current MVP

- [x] Responsive browser studio with prompt, ratio, and duration controls.
- [x] Server-side Replicate prediction creation and status polling.
- [x] Model-specific input field/value configuration without exposing credentials.
- [x] SQLite job history, private-beta password gate, session cookies, origin checks, and basic login/job limits.
- [x] Containerized single-instance deployment, health endpoint, security headers, tests, and CI.

## Required before real users

- [ ] Choose the exact Replicate model/version. Verify its current input schema, supported ratios/durations, output shape, license, latency, and per-generation price; smoke-test with an approved low-cost prompt.
- [ ] Provision a Replicate API token and store it in the production secret manager. Set the model-specific environment mappings and confirm token rotation/revocation procedures.
- [ ] Replace the shared access password with individual accounts, account recovery, session revocation, and per-user authorization. Add tenant ownership to every job query before allowing multiple customers.
- [ ] Add persistent object storage for generated videos, server-side transfer from provider output, signed playback URLs, lifecycle/retention policy, user deletion, and storage-failure handling. Replicate output URLs are not a permanent archive.
- [ ] Replace single-instance SQLite job storage with managed PostgreSQL and a durable worker/queue; add schema migrations, idempotency, retries/backoff, cancellation, and recovery of jobs after process restarts.
- [ ] Add per-user and per-IP quotas, concurrency caps, cost estimates, account spend limits, provider-budget alerts, and an operator kill switch. The current daily cap is shared by the private-beta deployment.
- [ ] Add prompt/content moderation and abuse reporting; publish acceptable-use, copyright, privacy, retention, and generated-content disclosure policies.

## Required before public launch

- [ ] Select the production host, domain, TLS reverse proxy, secret manager, backup destination, recovery objectives, and deployment/rollback process. Keep the application port private behind the proxy.
- [ ] Set the canonical HTTPS origin and secure cookies in production. Test reverse-proxy headers, request limits, health checks, and security headers from outside the host.
- [ ] Add structured observability with request IDs, latency/error metrics, provider status/cost tracking, alerts, and redaction rules for prompts, tokens, cookies, and media URLs.
- [ ] Add end-to-end browser tests for sign-in, generation, failures, history, playback, mobile layout, and keyboard/accessibility behavior. Add load, rate-limit, and recovery tests against staging.
- [ ] Enable repository secret scanning, dependency/container vulnerability scanning, and a reviewed update policy; document incident response and provider outage procedures.
- [ ] Complete accessibility and supported-browser review, privacy/legal review, and a staged release with a small invited cohort before general availability.

## Decisions to record

- [ ] Exact Replicate model/version and approved input/output schema.
- [ ] Production identity provider and account model.
- [ ] PostgreSQL/queue and object-storage providers, regions, retention, and backup policy.
- [ ] Host/domain, monthly spend ceiling, generation quotas, and launch cohort.
