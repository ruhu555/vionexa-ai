#!/usr/bin/env python3
"""Small, single-container private-beta API for the Vionexa studio."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("vionexa")
MAX_BODY_BYTES = 32 * 1024
SESSION_COOKIE = "vionexa_session"
SESSION_TTL = timedelta(hours=12)
ALLOWED_RATIOS = ("16:9", "9:16", "1:1")
ALLOWED_DURATIONS = (5, 10, 15)
ACTIVE_STATUSES = {"starting", "processing", "queued"}
FINAL_STATUSES = {"succeeded", "failed", "canceled"}


class APIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class ReplicateError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    database_path: Path
    public_origin: str
    cookie_secure: bool
    trust_proxy: bool
    access_password: str
    replicate_token: str
    replicate_model: str
    replicate_api_url: str
    prompt_field: str
    aspect_ratio_field: str
    duration_field: str
    ratio_values: dict[str, Any]
    duration_values: dict[str, Any]
    fixed_input: dict[str, Any]
    aspect_ratios: tuple[str, ...]
    durations: tuple[int, ...]
    max_jobs_per_day: int

    @property
    def provider_ready(self) -> bool:
        return bool(self.replicate_token and self.replicate_model and self.prompt_field)


def _csv_values(value: str, allowed: tuple[Any, ...], converter: Any) -> tuple[Any, ...]:
    values = tuple(converter(item.strip()) for item in value.split(",") if item.strip())
    if not values or any(item not in allowed for item in values):
        raise ValueError(f"Expected comma-separated values from: {', '.join(map(str, allowed))}")
    return tuple(dict.fromkeys(values))


def _json_object(name: str, default: str) -> dict[str, Any]:
    try:
        value = json.loads(os.getenv(name, default))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} must be a JSON object.") from exc
    if not isinstance(value, dict) or any(not isinstance(key, str) or not key for key in value):
        raise ValueError(f"{name} must be a JSON object with non-empty string keys.")
    return value


def load_config() -> Config:
    model = os.getenv("REPLICATE_MODEL", "").strip()
    if model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", model):
        raise ValueError("REPLICATE_MODEL must use the owner/model format.")

    api_url = os.getenv("REPLICATE_API_URL", "https://api.replicate.com/v1").rstrip("/")
    parsed_api_url = urlsplit(api_url)
    if parsed_api_url.scheme not in {"https", "http"} or not parsed_api_url.netloc:
        raise ValueError("REPLICATE_API_URL must be an absolute HTTP(S) URL.")
    if parsed_api_url.username or parsed_api_url.query or parsed_api_url.fragment:
        raise ValueError("REPLICATE_API_URL must not contain credentials, query parameters, or a fragment.")
    if parsed_api_url.scheme != "https" and parsed_api_url.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("REPLICATE_API_URL must use HTTPS outside local development.")

    ratios = _csv_values(os.getenv("VIDEO_ASPECT_RATIOS", "16:9,9:16"), ALLOWED_RATIOS, str)
    durations = _csv_values(os.getenv("VIDEO_DURATIONS", "5,10"), ALLOWED_DURATIONS, int)
    max_jobs = int(os.getenv("VIONEXA_MAX_JOBS_PER_DAY", "20"))
    if max_jobs < 1:
        raise ValueError("VIONEXA_MAX_JOBS_PER_DAY must be positive.")

    origin = os.getenv("VIONEXA_PUBLIC_ORIGIN", "http://localhost:8000").rstrip("/")
    parsed_origin = urlsplit(origin)
    if parsed_origin.scheme not in {"http", "https"} or not parsed_origin.netloc:
        raise ValueError("VIONEXA_PUBLIC_ORIGIN must be an absolute HTTP(S) origin.")
    if parsed_origin.path not in {"", "/"} or parsed_origin.query or parsed_origin.fragment or parsed_origin.username:
        raise ValueError("VIONEXA_PUBLIC_ORIGIN must contain only a scheme and host.")

    prompt_field = os.getenv("REPLICATE_PROMPT_FIELD", "prompt").strip()
    aspect_ratio_field = os.getenv("REPLICATE_ASPECT_RATIO_FIELD", "aspect_ratio").strip()
    duration_field = os.getenv("REPLICATE_DURATION_FIELD", "duration").strip()
    configured_fields = [field for field in (prompt_field, aspect_ratio_field, duration_field) if field]
    if len(configured_fields) != len(set(configured_fields)):
        raise ValueError("Replicate prompt, ratio, and duration input fields must be distinct.")

    return Config(
        host=os.getenv("VIONEXA_HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        database_path=Path(os.getenv("VIONEXA_DATABASE_PATH", str(ROOT / "data" / "vionexa.sqlite3"))),
        public_origin=origin,
        cookie_secure=os.getenv("VIONEXA_COOKIE_SECURE", "true").lower() in {"1", "true", "yes"},
        trust_proxy=os.getenv("VIONEXA_TRUST_PROXY", "false").lower() in {"1", "true", "yes"},
        access_password=os.getenv("VIONEXA_ACCESS_PASSWORD", ""),
        replicate_token=os.getenv("REPLICATE_API_TOKEN", ""),
        replicate_model=model,
        replicate_api_url=api_url,
        prompt_field=prompt_field,
        aspect_ratio_field=aspect_ratio_field,
        duration_field=duration_field,
        ratio_values=_json_object("REPLICATE_ASPECT_RATIO_VALUES", "{}"),
        duration_values=_json_object("REPLICATE_DURATION_VALUES", "{}"),
        fixed_input=_json_object("REPLICATE_FIXED_INPUT_JSON", "{}"),
        aspect_ratios=ratios,
        durations=durations,
        max_jobs_per_day=max_jobs,
    )


def initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                prompt TEXT NOT NULL,
                aspect_ratio TEXT NOT NULL,
                duration INTEGER NOT NULL,
                status TEXT NOT NULL,
                prediction_id TEXT,
                output_json TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created_at DESC);
            """
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _build_model_input(config: Config, prompt: str, ratio: str, duration: int) -> dict[str, Any]:
    if not config.prompt_field:
        raise APIError(503, "Configure REPLICATE_PROMPT_FIELD before enabling generation.")
    model_input: dict[str, Any] = dict(config.fixed_input)
    model_input[config.prompt_field] = prompt
    if config.aspect_ratio_field:
        model_input[config.aspect_ratio_field] = config.ratio_values.get(ratio, ratio)
    if config.duration_field:
        model_input[config.duration_field] = config.duration_values.get(str(duration), duration)
    return model_input


def _safe_job(row: sqlite3.Row) -> dict[str, Any]:
    output = json.loads(row["output_json"]) if row["output_json"] else None
    return {
        "id": row["id"],
        "prompt": row["prompt"],
        "aspect_ratio": row["aspect_ratio"],
        "duration": row["duration"],
        "status": row["status"],
        "output": output,
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _provider_request(config: Config, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    if not config.replicate_token or not config.replicate_model:
        raise APIError(503, "Video generation is not configured. Set the server-side Replicate token and model.")
    encoded_body = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        f"{config.replicate_api_url}{path}",
        data=encoded_body,
        method=method,
        headers={
            "Authorization": f"Bearer {config.replicate_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read(1024 * 1024 + 1)
            if len(payload) > 1024 * 1024:
                raise ReplicateError("Replicate returned an oversized response.")
            result = json.loads(payload)
    except HTTPError as exc:
        LOG.warning("Replicate returned HTTP %s", exc.code)
        raise ReplicateError(f"Replicate returned HTTP {exc.code}.") from exc
    except (URLError, TimeoutError) as exc:
        LOG.warning("Replicate request failed: %s", type(exc).__name__)
        raise ReplicateError("Could not reach Replicate.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReplicateError("Replicate returned invalid JSON.") from exc
    if not isinstance(result, dict):
        raise ReplicateError("Replicate returned an unexpected response.")
    return result


def _normalize_prediction(
    prediction: dict[str, Any],
) -> tuple[str, str | None, str | None, str | None]:
    status = prediction.get("status")
    if not isinstance(status, str) or status not in ACTIVE_STATUSES | FINAL_STATUSES:
        raise ReplicateError("Replicate returned an unsupported prediction status.")
    prediction_id = prediction.get("id")
    if prediction_id is not None and not isinstance(prediction_id, str):
        raise ReplicateError("Replicate returned an invalid prediction identifier.")
    output = prediction.get("output")
    output_json = json.dumps(output) if output is not None else None
    error = "Video generation failed. Please try again." if status == "failed" else None
    return status, prediction_id, output_json, error


class RequestRateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [item for item in self._attempts.get(key, []) if now - item < self.window_seconds]
            if len(recent) >= self.limit:
                self._attempts[key] = recent
                return False
            recent.append(now)
            self._attempts[key] = recent
            if len(self._attempts) > 1024:
                self._attempts = {
                    address: valid
                    for address, items in self._attempts.items()
                    if (valid := [item for item in items if now - item < self.window_seconds])
                }
            return True


def create_server(config: Config) -> ThreadingHTTPServer:
    initialize_database(config.database_path)
    login_limiter = RequestRateLimiter(5, 15 * 60)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Vionexa/1"

        def version_string(self) -> str:
            return self.server_version

        def log_message(self, format_string: str, *args: Any) -> None:
            LOG.info("%s - %s", self.client_address[0], format_string % args)

        def end_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            if config.cookie_secure:
                self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "media-src 'self' https:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'",
            )
            super().end_headers()

        def _send_json(self, status: int, payload: dict[str, Any], headers: dict[str, str] | None = None) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, message: str) -> None:
            self._send_json(status, {"error": message})

        def _body(self) -> dict[str, Any]:
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                raise APIError(415, "Content-Type must be application/json.")
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise APIError(400, "Invalid Content-Length.") from exc
            if size < 1 or size > MAX_BODY_BYTES:
                raise APIError(413, "Request body must be between 1 byte and 32 KB.")
            try:
                data = json.loads(self.rfile.read(size))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise APIError(400, "Request body must be valid JSON.") from exc
            if not isinstance(data, dict):
                raise APIError(400, "Request body must be a JSON object.")
            return data

        def _require_same_origin(self) -> None:
            if self.headers.get("Origin", "").rstrip("/") != config.public_origin:
                raise APIError(403, "Request origin is not allowed.")

        def _session_hash(self) -> str | None:
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            morsel = cookie.get(SESSION_COOKIE)
            if morsel is None:
                return None
            token_hash = _hash_token(morsel.value)
            now = _iso(_now())
            with sqlite3.connect(config.database_path) as connection:
                row = connection.execute(
                    "SELECT token_hash FROM sessions WHERE token_hash = ? AND expires_at > ?",
                    (token_hash, now),
                ).fetchone()
            return row[0] if row else None

        def _require_session(self) -> str:
            token_hash = self._session_hash()
            if token_hash is None:
                raise APIError(401, "Sign in to continue.")
            return token_hash

        def _client_address(self) -> str:
            if config.trust_proxy:
                forwarded = self.headers.get("X-Forwarded-For", "")
                if forwarded:
                    candidate = forwarded.split(",")[-1].strip()
                    try:
                        return str(ipaddress.ip_address(candidate))
                    except ValueError:
                        pass
            return self.client_address[0]

        def _cookie(self, value: str, max_age: int) -> str:
            cookie = SimpleCookie()
            cookie[SESSION_COOKIE] = value
            cookie[SESSION_COOKIE]["path"] = "/"
            cookie[SESSION_COOKIE]["httponly"] = True
            cookie[SESSION_COOKIE]["samesite"] = "Strict"
            cookie[SESSION_COOKIE]["max-age"] = str(max_age)
            if config.cookie_secure:
                cookie[SESSION_COOKIE]["secure"] = True
            return cookie.output(header="").strip()

        def _handle_api(self, method: str, path: str) -> bool:
            try:
                if path == "/api/health" and method == "GET":
                    self._send_json(200, {"status": "ok"})
                    return True
                if path == "/api/config" and method == "GET":
                    self._send_json(
                        200,
                        {
                            "aspect_ratios": config.aspect_ratios,
                            "durations": config.durations,
                            "auth_ready": len(config.access_password) >= 16,
                            "provider_ready": config.provider_ready,
                        },
                    )
                    return True
                if path == "/api/session" and method == "GET":
                    self._send_json(200, {"authenticated": self._session_hash() is not None})
                    return True
                if path == "/api/auth/login" and method == "POST":
                    self._require_same_origin()
                    remote = self._client_address()
                    if not login_limiter.allow(remote):
                        raise APIError(429, "Too many sign-in attempts. Try again later.")
                    if len(config.access_password) < 16:
                        raise APIError(503, "Set a private-beta access password of at least 16 characters.")
                    supplied = self._body().get("password")
                    if not isinstance(supplied, str) or not hmac.compare_digest(supplied, config.access_password):
                        raise APIError(401, "Incorrect access password.")
                    token = secrets.token_urlsafe(32)
                    expires = _iso(_now() + SESSION_TTL)
                    with sqlite3.connect(config.database_path) as connection:
                        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(_now()),))
                        connection.execute(
                            "INSERT INTO sessions(token_hash, expires_at) VALUES (?, ?)",
                            (_hash_token(token), expires),
                        )
                    self._send_json(
                        200,
                        {"authenticated": True},
                        {"Set-Cookie": self._cookie(token, int(SESSION_TTL.total_seconds()))},
                    )
                    return True
                if path == "/api/auth/logout" and method == "POST":
                    self._require_same_origin()
                    token_hash = self._session_hash()
                    if token_hash:
                        with sqlite3.connect(config.database_path) as connection:
                            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                    self._send_json(200, {"authenticated": False}, {"Set-Cookie": self._cookie("", 0)})
                    return True
                if path == "/api/videos" and method == "POST":
                    self._require_same_origin()
                    self._require_session()
                    self._create_job()
                    return True
                if path == "/api/videos" and method == "GET":
                    self._require_session()
                    with sqlite3.connect(config.database_path) as connection:
                        connection.row_factory = sqlite3.Row
                        rows = connection.execute(
                            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT 50"
                        ).fetchall()
                    self._send_json(200, {"jobs": [_safe_job(row) for row in rows]})
                    return True
                if path.startswith("/api/videos/") and method == "GET":
                    self._require_session()
                    job_id = path.removeprefix("/api/videos/")
                    try:
                        job_id = str(uuid.UUID(job_id))
                    except ValueError as exc:
                        raise APIError(404, "Video job not found.") from exc
                    self._read_job(job_id)
                    return True
                if path.startswith("/api/"):
                    self._error(405 if path in {"/api/auth/login", "/api/auth/logout", "/api/videos"} else 404,
                                "Method not allowed." if path in {"/api/auth/login", "/api/auth/logout", "/api/videos"} else "API route not found.")
                    return True
                return False
            except APIError as exc:
                self._error(exc.status, exc.message)
                return True
            except sqlite3.Error:
                LOG.exception("Database operation failed")
                self._error(500, "The application could not save this request.")
                return True

        def _create_job(self) -> None:
            body = self._body()
            prompt = body.get("prompt")
            ratio = body.get("aspect_ratio")
            duration = body.get("duration")
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 500:
                raise APIError(400, "Prompt must contain between 1 and 500 characters.")
            if ratio not in config.aspect_ratios:
                raise APIError(400, "Select a supported aspect ratio.")
            if isinstance(duration, bool) or duration not in config.durations:
                raise APIError(400, "Select a supported clip duration.")
            if not config.provider_ready:
                raise APIError(503, "Video generation is not configured. Set the server-side Replicate token and model.")
            model_input = _build_model_input(config, prompt.strip(), ratio, duration)
            job_id = str(uuid.uuid4())
            now = _iso(_now())
            with sqlite3.connect(config.database_path, isolation_level=None) as connection:
                connection.execute("BEGIN IMMEDIATE")
                since = _iso(_now() - timedelta(hours=24))
                (job_count,) = connection.execute(
                    "SELECT COUNT(*) FROM jobs WHERE created_at >= ?",
                    (since,),
                ).fetchone()
                if job_count >= config.max_jobs_per_day:
                    raise APIError(429, "Daily generation limit reached. Try again tomorrow.")
                connection.execute(
                    """INSERT INTO jobs(id, prompt, aspect_ratio, duration, status, created_at, updated_at)
                       VALUES (?, ?, ?, ?, 'starting', ?, ?)""",
                    (job_id, prompt.strip(), ratio, duration, now, now),
                )
                connection.execute("COMMIT")
            try:
                model = quote(config.replicate_model, safe="/")
                prediction = _provider_request(
                    config,
                    "POST",
                    f"/models/{model}/predictions",
                    {"input": model_input},
                )
                status, prediction_id, output_json, error = _normalize_prediction(prediction)
                if not prediction_id:
                    raise ReplicateError("Replicate returned no prediction identifier.")
                if status != "succeeded":
                    output_json = None
                now = _iso(_now())
                with sqlite3.connect(config.database_path) as connection:
                    connection.execute(
                        """UPDATE jobs SET status=?, prediction_id=?, output_json=?, error=?, updated_at=?
                           WHERE id=?""",
                        (status, prediction_id, output_json, error, now, job_id),
                    )
                    connection.row_factory = sqlite3.Row
                    row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
                self._send_json(201, {"job": _safe_job(row)})
            except ReplicateError as exc:
                LOG.warning("Replicate prediction creation failed: %s", exc)
                with sqlite3.connect(config.database_path) as connection:
                    connection.execute(
                        "UPDATE jobs SET status='failed', error=?, updated_at=? WHERE id=?",
                        ("Could not start video generation. Check provider configuration and try again.", _iso(_now()), job_id),
                    )
                raise APIError(502, "Could not start video generation. Check provider configuration and try again.") from exc

        def _read_job(self, job_id: str) -> None:
            with sqlite3.connect(config.database_path) as connection:
                connection.row_factory = sqlite3.Row
                row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise APIError(404, "Video job not found.")
            if row["status"] in ACTIVE_STATUSES and row["prediction_id"]:
                prediction_id = quote(row["prediction_id"], safe="")
                try:
                    prediction = _provider_request(config, "GET", f"/predictions/{prediction_id}")
                    status, _, output_json, error = _normalize_prediction(prediction)
                except ReplicateError as exc:
                    LOG.warning("Replicate status request failed: %s", exc)
                    raise APIError(502, "Could not refresh video status. Try again shortly.") from exc
                if status != "succeeded":
                    output_json = None
                with sqlite3.connect(config.database_path) as connection:
                    connection.execute(
                        "UPDATE jobs SET status=?, output_json=?, error=?, updated_at=? WHERE id=?",
                        (status, output_json, error, _iso(_now()), job_id),
                    )
                    connection.row_factory = sqlite3.Row
                    row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            self._send_json(200, {"job": _safe_job(row)})

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if self._handle_api("GET", path):
                return
            static_files = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/index.html": ("index.html", "text/html; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/favicon.svg": ("favicon.svg", "image/svg+xml"),
            }
            static = static_files.get(path)
            if static is None:
                self._error(404, "Not found.")
                return
            filename, content_type = static
            try:
                data = (ROOT / filename).read_bytes()
            except OSError:
                self._error(500, "A required application file is missing.")
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if not self._handle_api("POST", path):
                self._error(404, "Not found.")

        def do_HEAD(self) -> None:
            path = urlsplit(self.path).path
            static_files = {
                "/": "index.html",
                "/index.html": "index.html",
                "/styles.css": "styles.css",
                "/app.js": "app.js",
                "/favicon.svg": "favicon.svg",
            }
            filename = static_files.get(path)
            if filename is None:
                self._error(404, "Not found.")
                return
            self.send_response(200)
            self.send_header("Content-Length", str((ROOT / filename).stat().st_size))
            self.end_headers()

    server = ThreadingHTTPServer((config.host, config.port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(message)s")
    os.umask(0o077)
    config = load_config()
    initialize_database(config.database_path)
    if len(config.access_password) < 16:
        LOG.warning("Private-beta sign-in disabled: set VIONEXA_ACCESS_PASSWORD to at least 16 characters.")
    if not config.provider_ready:
        LOG.warning("Video generation disabled: set REPLICATE_API_TOKEN and REPLICATE_MODEL.")
    server = create_server(config)
    LOG.info("Vionexa listening on %s:%s", config.host, config.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("Shutting down Vionexa")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
