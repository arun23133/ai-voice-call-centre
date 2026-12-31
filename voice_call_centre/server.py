import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .analysis import analyse_transcript
from .config import Config
from .errors import CallCentreError, ValidationError
from .service import CallCentreService
from .store import JsonStore

log = logging.getLogger("voice_call_centre.server")
WEB = Path(__file__).parent / "web" / "index.html"


def make_handler(svc, config):
    class Handler(BaseHTTPRequestHandler):
        server_version = "VoiceCallCentre/1.0"

        def log_message(self, fmt, *args):
            log.info("%s - %s", self.address_string(), fmt % args)

        def _send(self, code, body, ctype="application/json"):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ValidationError("invalid Content-Length")
            if n < 0 or n > config.max_body_bytes:
                raise ValidationError("request body too large")
            if n == 0:
                return {}
            try:
                return json.loads(self.rfile.read(n))
            except json.JSONDecodeError:
                raise ValidationError("body must be valid JSON")

        def _obj(self, data):
            if not isinstance(data, dict):
                raise ValidationError("request body must be a JSON object")
            return data

        def do_GET(self):
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            q = parse_qs(u.query)
            try:
                if path == "/":
                    return self._send(200, WEB.read_bytes(),
                                      "text/html; charset=utf-8")
                if path == "/health":
                    return self._send(200, {"status": "ok",
                                            **svc.analytics()})
                if path == "/api/analytics":
                    return self._send(200, svc.analytics())
                if path == "/api/campaigns":
                    return self._send(200, svc.list_campaigns())
                if path == "/api/agents":
                    return self._send(200, svc.list_agents())
                if path == "/api/contacts":
                    return self._send(200, svc.list_contacts())
                if path == "/api/dnd":
                    return self._send(200, svc.list_dnd())
                if path == "/api/recordings":
                    return self._send(200, svc.list_recordings())
                if path == "/api/calls":
                    return self._send(200, svc.list_calls(
                        q.get("status", [None])[0],
                        q.get("campaign_id", [None])[0]))
                parts = [unquote(x) for x in path.split("/")]
                if len(parts) == 4 and parts[1:3] == ["api", "calls"]:
                    return self._send(200, svc.get_call(parts[3]))
                if len(parts) == 4 and parts[1:3] == ["api", "campaigns"]:
                    return self._send(200, svc.get_campaign(parts[3]))
                return self._send(404, {"error": "not found", "path": path})
            except CallCentreError as e:
                return self._send(e.status, {"error": str(e)})
            except Exception:
                log.exception("unhandled")
                return self._send(500, {"error": "internal error"})

        def do_POST(self):
            path = urlparse(self.path).path.rstrip("/") or "/"
            try:
                d = self._obj(self._body())
                parts = [unquote(x) for x in path.split("/")]
                if path == "/api/campaigns":
                    return self._send(201, svc.create_campaign(d))
                if path == "/api/agents":
                    return self._send(201, svc.create_agent(d))
                if path == "/api/contacts":
                    return self._send(201, svc.add_contact(d))
                if path == "/api/dnd":
                    return self._send(201, svc.add_dnd(d.get("phone"),
                                                       d.get("reason")))
                if path == "/api/compliance/check":
                    return self._send(200, svc.check_compliance(
                        d.get("campaign_id"), d.get("contact_id"),
                        d.get("hour")))
                if path == "/api/calls":
                    return self._send(201, svc.enqueue_call(d))
                if path == "/api/calls/route":
                    return self._send(200, svc.route_next(d.get("agent_id")))
                if path == "/api/analyse":
                    return self._send(200, analyse_transcript(
                        d.get("transcript")))
                if len(parts) == 5 and parts[1:3] == ["api", "calls"]:
                    action = parts[4]
                    if action == "start":
                        return self._send(200, svc.start_call(parts[3]))
                    if action == "complete":
                        return self._send(200, svc.complete_call(parts[3], d))
                    if action == "simulate":
                        return self._send(200, svc.simulate_call(parts[3]))
                if len(parts) == 5 and parts[1:3] == ["api", "campaigns"] \
                        and parts[4] == "status":
                    return self._send(200, svc.set_campaign_status(
                        parts[3], d.get("status")))
                if len(parts) == 5 and parts[1:3] == ["api", "agents"] \
                        and parts[4] == "status":
                    return self._send(200, svc.set_agent_status(
                        parts[3], d.get("status")))
                return self._send(404, {"error": "not found", "path": path})
            except CallCentreError as e:
                return self._send(e.status, {"error": str(e)})
            except Exception:
                log.exception("unhandled")
                return self._send(500, {"error": "internal error"})

        def do_DELETE(self):
            path = urlparse(self.path).path.rstrip("/") or "/"
            try:
                d = self._obj(self._body())
                if path == "/api/dnd":
                    return self._send(200, svc.remove_dnd(d.get("phone")))
                return self._send(404, {"error": "not found", "path": path})
            except CallCentreError as e:
                return self._send(e.status, {"error": str(e)})
            except Exception:
                log.exception("unhandled")
                return self._send(500, {"error": "internal error"})

    return Handler


def serve(config=None, seed=False):
    config = config or Config.from_env()
    svc = CallCentreService(JsonStore(config.data_path))
    if seed:
        from .demo_data import seed_demo
        print("Demo seed:", json.dumps(seed_demo(svc)["analytics"]))
    httpd = ThreadingHTTPServer((config.host, config.port),
                                make_handler(svc, config))
    print(f"AI voice call centre on http://{config.host}:{config.port}  "
          "(Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
