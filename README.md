# Vionexa AI

Vionexa is a browser-based text-to-video studio with a server-side Replicate integration. The app creates generation jobs, saves their status in SQLite, polls Replicate, and plays completed video URLs in the studio.

This is a **private-beta single-container MVP**, not a public multi-tenant production service. All signed-in users share one access password and job history. Replicate output URLs may expire; persistent media storage and individual accounts are tracked in [`ROADMAP.md`](ROADMAP.md).

## Run locally

Requirements: Python 3.12+ and Docker Compose v2. The runtime has no third-party Python or JavaScript dependencies.

1. Copy `.env.example` to `.env`.
2. Set `VIONEXA_ACCESS_PASSWORD` to a unique random password with at least 16 characters.
3. Set `REPLICATE_API_TOKEN` using a token from your Replicate account, and `REPLICATE_MODEL` to an available `owner/model`.
4. Check the selected model's current input schema and configure its prompt, ratio, duration, and fixed input values in `.env`.
5. Start the app:

   ```sh
   docker compose up --build
   ```

6. Open <http://localhost:8000>, sign in with the private-beta password, and submit a prompt. Video generation uses paid Replicate credits.

For a local run without Docker, create a Python virtual environment only if you prefer isolation, configure the same environment variables, then run:

```sh
python3 server.py
```

The SQLite database is stored in `data/vionexa.sqlite3`. Back up this directory before upgrading or moving the deployment. The Compose service binds to localhost; put it behind a TLS-terminating reverse proxy for remote access.

## Replicate model configuration

Model schemas differ. The app does not assume every Replicate model accepts the same aspect-ratio or duration options:

- `REPLICATE_MODEL`: model slug in `owner/model` form.
- `REPLICATE_PROMPT_FIELD`: model input field for the prompt.
- `REPLICATE_ASPECT_RATIO_FIELD` and `REPLICATE_DURATION_FIELD`: model input fields; set either to an empty value to omit that setting.
- `REPLICATE_ASPECT_RATIO_VALUES` and `REPLICATE_DURATION_VALUES`: optional JSON maps from the studio values to the exact values accepted by the selected model.
- `REPLICATE_FIXED_INPUT_JSON`: optional JSON object for additional model inputs.
- `VIDEO_ASPECT_RATIOS` and `VIDEO_DURATIONS`: studio options, constrained to values supported by the app.

For production, set `VIONEXA_PUBLIC_ORIGIN` to the canonical `https://` origin and `VIONEXA_COOKIE_SECURE=true`. If a trusted reverse proxy overwrites `X-Forwarded-For` with the actual client IP, set `VIONEXA_TRUST_PROXY=true`; keep the app port private behind that proxy. Keep the Replicate token only in the server's environment or secret manager; never put it in browser code or commit it.

## Development

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile server.py tests/test_server.py
node --check app.js
```

CI runs those checks and builds the container. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the change workflow and [`ROADMAP.md`](ROADMAP.md) for the remaining launch tasks and decisions.
