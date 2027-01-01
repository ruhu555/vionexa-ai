# Contributing

## Development loop

- Keep changes focused and explain behavior changes in the pull request.
- Never commit `.env`, Replicate tokens, generated media, or SQLite database files.
- Add or update tests for backend behavior and API validation.
- Run the Python tests, Python compile check, and JavaScript syntax check before opening a pull request.
- Keep credentials and provider calls on the server. Do not log prompts, tokens, cookies, or provider response bodies.

## Pull requests

Include the user-facing change, API/configuration changes, validation performed, and any remaining rollout steps. Changes that alter model inputs must document the selected model schema and test its mapping. Production/deployment changes should update the relevant checklist in `ROADMAP.md`.

## Current architecture constraints

The first release is intentionally a single-container private beta. SQLite, one shared access password, and provider-hosted output URLs are not suitable for a public multi-user service or horizontal scaling. Do not remove the launch gates in `ROADMAP.md` without replacing those limitations.
