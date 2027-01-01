import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from unittest.mock import patch

import server


class ReplicateMockHandler(BaseHTTPRequestHandler):
    requests = []
    prediction_status = "processing"

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.requests.append((self.command, self.path, self.headers.get("Authorization"), body))
        response = {"id": "pred-123", "status": "processing"}
        self._respond(201, response)

    def do_GET(self):
        self.requests.append((self.command, self.path, self.headers.get("Authorization"), None))
        output = "https://replicate.delivery/video.mp4" if self.prediction_status == "succeeded" else None
        self._respond(200, {"id": "pred-123", "status": self.prediction_status, "output": output})

    def _respond(self, status, response):
        data = json.dumps(response).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


class VionexaAPITest(unittest.TestCase):
    def setUp(self):
        ReplicateMockHandler.requests = []
        ReplicateMockHandler.prediction_status = "processing"
        self.temp_dir = tempfile.TemporaryDirectory()
        self.replicate = ThreadingHTTPServer(("127.0.0.1", 0), ReplicateMockHandler)
        threading.Thread(target=self.replicate.serve_forever, daemon=True).start()
        self.app_port = self._free_port()
        self.origin = f"http://127.0.0.1:{self.app_port}"
        self.env = patch.dict(
            os.environ,
            {
                "VIONEXA_HOST": "127.0.0.1",
                "PORT": str(self.app_port),
                "VIONEXA_DATABASE_PATH": str(Path(self.temp_dir.name) / "test.sqlite3"),
                "VIONEXA_PUBLIC_ORIGIN": self.origin,
                "VIONEXA_ACCESS_PASSWORD": "private-beta-password-123",
                "VIONEXA_COOKIE_SECURE": "false",
                "REPLICATE_API_TOKEN": "test-token",
                "REPLICATE_MODEL": "test/model",
                "REPLICATE_API_URL": f"http://127.0.0.1:{self.replicate.server_port}/v1",
                "REPLICATE_PROMPT_FIELD": "prompt",
                "REPLICATE_ASPECT_RATIO_FIELD": "aspect_ratio",
                "REPLICATE_DURATION_FIELD": "duration",
                "VIDEO_ASPECT_RATIOS": "16:9,9:16",
                "VIDEO_DURATIONS": "5,10",
            },
        )
        self.env.start()
        self.config = server.load_config()
        self.app = server.create_server(self.config)
        threading.Thread(target=self.app.serve_forever, daemon=True).start()
        self.opener = build_opener(HTTPCookieProcessor())

    def tearDown(self):
        self.app.shutdown()
        self.app.server_close()
        self.replicate.shutdown()
        self.replicate.server_close()
        self.env.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def _free_port():
        from socket import socket

        with socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def _request(self, method, path, body=None, origin=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(
            self.origin + path,
            data=data,
            method=method,
            headers={
                **({"Content-Type": "application/json"} if body is not None else {}),
                **({"Origin": origin or self.origin} if method == "POST" else {}),
            },
        )
        try:
            with self.opener.open(request, timeout=3) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_requires_login_and_rejects_cross_origin_post(self):
        status, config = self._request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertTrue(config["auth_ready"])
        self.assertTrue(config["provider_ready"])

        status, response = self._request("POST", "/api/videos", {"prompt": "A test", "aspect_ratio": "16:9", "duration": 5})
        self.assertEqual(status, 401)
        self.assertIn("Sign in", response["error"])

        status, _ = self._request("POST", "/api/auth/login", {"password": "private-beta-password-123"}, origin="https://attacker.example")
        self.assertEqual(status, 403)

    def test_login_generation_and_status_polling(self):
        status, response = self._request("POST", "/api/auth/login", {"password": "private-beta-password-123"})
        self.assertEqual(status, 200)
        self.assertTrue(response["authenticated"])

        status, response = self._request(
            "POST",
            "/api/videos",
            {"prompt": "A red kite above the sea", "aspect_ratio": "9:16", "duration": 10},
        )
        self.assertEqual(status, 201)
        job = response["job"]
        self.assertEqual(job["status"], "processing")
        self.assertEqual(ReplicateMockHandler.requests[0][1], "/v1/models/test/model/predictions")
        self.assertEqual(ReplicateMockHandler.requests[0][2], "Bearer test-token")
        self.assertEqual(
            ReplicateMockHandler.requests[0][3]["input"],
            {"prompt": "A red kite above the sea", "aspect_ratio": "9:16", "duration": 10},
        )

        ReplicateMockHandler.prediction_status = "succeeded"
        status, response = self._request("GET", f"/api/videos/{job['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(response["job"]["status"], "succeeded")
        self.assertEqual(response["job"]["output"], "https://replicate.delivery/video.mp4")

    def test_validates_model_fields_and_values(self):
        self._request("POST", "/api/auth/login", {"password": "private-beta-password-123"})
        for body in (
            {"prompt": " ", "aspect_ratio": "16:9", "duration": 5},
            {"prompt": "Valid", "aspect_ratio": "4:3", "duration": 5},
            {"prompt": "Valid", "aspect_ratio": "16:9", "duration": 30},
        ):
            status, _ = self._request("POST", "/api/videos", body)
            self.assertEqual(status, 400)
        self.assertEqual(ReplicateMockHandler.requests, [])

    def test_supports_model_specific_input_mappings(self):
        mapped = server.Config(
            **{
                **self.config.__dict__,
                "prompt_field": "text",
                "aspect_ratio_field": "format",
                "duration_field": "seconds",
                "ratio_values": {"9:16": "portrait"},
                "duration_values": {"10": "10s"},
                "fixed_input": {"quality": "high"},
            }
        )
        self.assertEqual(
            server._build_model_input(mapped, "A test prompt", "9:16", 10),
            {"quality": "high", "text": "A test prompt", "format": "portrait", "seconds": "10s"},
        )


if __name__ == "__main__":
    unittest.main()
