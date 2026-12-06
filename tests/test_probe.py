import http.server
import json
import threading
import unittest

from probe import normalize_base_url, probe_chat, probe_cors, probe_models


class _MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/v1/models":
            body = json.dumps({"object": "list", "data": [{"id": "demo-model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if payload.get("stream"):
            chunks = (
                'data: {"choices":[{"delta":{"content":"OK"}}]}\n\n'
                'data: {"choices":[]}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(chunks)))
            self.end_headers()
            self.wfile.write(chunks)
            return

        body = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}/v1"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_normalize_base_url(self) -> None:
        self.assertEqual(normalize_base_url("https://example.com/v1/"), "https://example.com/v1")
        with self.assertRaises(ValueError):
            normalize_base_url("example.com/v1")

    def test_probe_models_and_cors(self) -> None:
        models = probe_models(self.base_url)
        self.assertTrue(models.ok)
        self.assertEqual(models.detail["count"], 1)
        self.assertEqual(models.detail["sample"], ["demo-model"])

        cors = probe_cors(self.base_url)
        self.assertTrue(cors.ok)
        self.assertEqual(cors.status, 204)
        self.assertEqual(cors.detail["allow_origin"], "*")

    def test_probe_chat_non_stream_and_stream(self) -> None:
        non_stream = probe_chat(self.base_url, model="demo-model", stream=False)
        self.assertTrue(non_stream.ok)
        self.assertEqual(non_stream.detail["reply"], "OK")

        streamed = probe_chat(self.base_url, model="demo-model", stream=True)
        self.assertTrue(streamed.ok)
        self.assertEqual(streamed.detail["reply"], "OK")
        self.assertIsNotNone(streamed.detail["ttft_ms"])


if __name__ == "__main__":
    unittest.main()
