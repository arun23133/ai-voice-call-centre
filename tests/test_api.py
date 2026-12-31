import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from voice_call_centre import CallCentreService
from voice_call_centre.config import Config
from voice_call_centre.demo_data import seed_demo
from voice_call_centre.server import make_handler


class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc = CallCentreService()
        seed_demo(cls.svc)
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(cls.svc, Config()))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def req(self, method, path, body=None, raw=None):
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                payload = resp.read()
                try:
                    return resp.status, json.loads(payload or b"{}"), resp.headers
                except json.JSONDecodeError:
                    return resp.status, payload.decode(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    def test_health_and_security_headers(self):
        code, body, headers = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("default-src 'self'",
                      headers.get("Content-Security-Policy", ""))

    def test_ui_served_with_escaping_helper(self):
        code, body, _ = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("const esc=", body)
        self.assertIn("simulated", body)

    def test_analytics_endpoint(self):
        code, body, _ = self.req("GET", "/api/analytics")
        self.assertEqual(code, 200)
        self.assertIn("connect_rate", body)

    def test_campaigns_and_calls_endpoints(self):
        code, camps, _ = self.req("GET", "/api/campaigns")
        self.assertEqual(code, 200)
        self.assertEqual(len(camps), 3)
        code, calls, _ = self.req("GET", "/api/calls?status=blocked_compliance")
        self.assertEqual(len(calls), 2)

    def test_create_flow_via_api(self):
        code, camp, _ = self.req("POST", "/api/campaigns",
                                 {"name": "API Camp", "required_skill": "sales"})
        self.assertEqual(code, 201)
        code, contact, _ = self.req(
            "POST", "/api/contacts",
            {"name": "Api <script>alert(1)</script>",
             "phone": "+91 90000 99999", "consent": True})
        self.assertEqual(code, 201)
        code, call, _ = self.req("POST", "/api/calls",
                                 {"campaign_id": camp["id"],
                                  "contact_id": contact["id"], "hour": 11})
        self.assertEqual(code, 201)
        code, done, _ = self.req("POST", f"/api/calls/{call['id']}/simulate", {})
        self.assertEqual(code, 200)
        self.assertIn(done["status"], ("completed", "failed"))

    def test_analyse_endpoint(self):
        code, body, _ = self.req(
            "POST", "/api/analyse",
            {"transcript": "Customer: great, thank you, resolved"})
        self.assertEqual(code, 200)
        self.assertEqual(body["sentiment"], "positive")

    def test_validation_error_422(self):
        code, _, _ = self.req("POST", "/api/campaigns", {"name": ""})
        self.assertEqual(code, 422)

    def test_not_found_404(self):
        code, _, _ = self.req("GET", "/api/calls/call-9999")
        self.assertEqual(code, 404)

    def test_oversized_body_rejected(self):
        code, _, _ = self.req("POST", "/api/analyse",
                              raw=b'{"transcript":"' + b"x" * 300000 + b'"}')
        self.assertEqual(code, 422)

    def test_dnd_endpoint_roundtrip(self):
        code, _, _ = self.req("POST", "/api/dnd", {"phone": "+91 90000 88888"})
        self.assertEqual(code, 201)
        code, body, _ = self.req("DELETE", "/api/dnd",
                                 {"phone": "+91 90000 88888"})
        self.assertEqual(code, 200)
        self.assertTrue(body["removed"])


if __name__ == "__main__":
    unittest.main()
