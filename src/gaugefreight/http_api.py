import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class UnknownOperation(LookupError):
    pass


def dispatch(app, method, target, body=None):
    path = urlsplit(target).path
    if method == "GET" and path == "/healthz":
        return 200, {"status": "ready"}
    if method == "GET" and path == "/routes":
        return 200, {"operations": [f"POST /api/{name}" for name in sorted(app.operations)]}
    if method != "POST" or not path.startswith("/api/"):
        return 404, {"error": "unknown route"}
    try:
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        return 200, app.call(path.removeprefix("/api/"), body)
    except UnknownOperation:
        return 404, {"error": "unknown operation"}
    except (ValueError, OverflowError) as error:
        return 400, {"error": str(error)}
    except LookupError as error:
        return 404, {"error": str(error)}


def serve(app, host, port):
    class JsonHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.respond(*dispatch(app, "GET", self.path))

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 1 <= length <= 2_000_000:
                    raise ValueError("request length outside allowed range")
                body = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeError) as error:
                self.respond(400, {"error": str(error)})
                return
            self.respond(*dispatch(app, "POST", self.path, body))

        def respond(self, status, body):
            message = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

    with ThreadingHTTPServer((host, port), JsonHandler) as server:
        server.serve_forever()
