"""A fake hosted MCP server with OAuth 2.1: metadata, dynamic registration, PKCE, refresh. For tests only."""
import base64
import hashlib
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeHosted:
    def __init__(self, registration=True, open_access=False):
        self.registration, self.open_access = registration, open_access
        self.clients, self.codes, self.valid, self.refresh = {}, {}, set(), {}
        self.n, self.calls, self.token_requests, self.seen_auth = 0, [], [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _json(self, code, obj, headers=None):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                if url.path == "/.well-known/oauth-protected-resource/mcp":
                    return self._json(200, {"resource": outer.base + "/mcp", "authorization_servers": [outer.base],
                                            "scopes_supported": ["read", "write"]})
                if url.path == "/.well-known/oauth-authorization-server":
                    meta = {"issuer": outer.base, "authorization_endpoint": outer.base + "/authorize",
                            "token_endpoint": outer.base + "/token", "code_challenge_methods_supported": ["S256"]}
                    if outer.registration:
                        meta["registration_endpoint"] = outer.base + "/register"
                    return self._json(200, meta)
                if url.path == "/authorize":
                    if q.get("client_id") not in outer.clients or q.get("redirect_uri") not in outer.clients[q["client_id"]] \
                            or q.get("code_challenge_method") != "S256" or q.get("resource") != outer.base + "/mcp":
                        return self._json(400, {"error": "invalid_request"})
                    outer.n += 1
                    code = f"code-{outer.n}"
                    outer.codes[code] = q
                    self.send_response(302)
                    self.send_header("Location", q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]}))
                    self.end_headers()
                    return
                self._json(404, {})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path == "/register":
                    if not outer.registration:
                        return self._json(404, {})
                    reg = json.loads(body)
                    assert reg["token_endpoint_auth_method"] == "none"
                    cid = f"client-{len(outer.clients) + 1}"
                    outer.clients[cid] = reg["redirect_uris"]
                    return self._json(201, {"client_id": cid})
                if self.path == "/token":
                    f = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()}
                    outer.token_requests.append(f)
                    if f.get("grant_type") == "authorization_code":
                        q = outer.codes.pop(f.get("code"), None)
                        want = q and base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
                        if not q or want != q["code_challenge"] or f.get("client_id") != q["client_id"] or f.get("redirect_uri") != q["redirect_uri"]:
                            return self._json(400, {"error": "invalid_grant"})
                    elif f.get("grant_type") == "refresh_token":
                        if outer.refresh.pop(f.get("refresh_token"), None) != f.get("client_id"):
                            return self._json(400, {"error": "invalid_grant"})
                    else:
                        return self._json(400, {"error": "unsupported_grant_type"})
                    outer.n += 1
                    access, refresh = f"at-{outer.n}", f"rt-{outer.n}"
                    outer.valid.add(access)
                    outer.refresh[refresh] = f["client_id"]
                    return self._json(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600, "token_type": "Bearer"})
                if self.path == "/mcp":
                    auth = self.headers.get("Authorization", "")
                    outer.seen_auth.append(auth)
                    if not outer.open_access and auth.removeprefix("Bearer ") not in outer.valid:
                        return self._json(401, {"error": "unauthorized"}, {"WWW-Authenticate":
                            f'Bearer resource_metadata="{outer.base}/.well-known/oauth-protected-resource/mcp", scope="read write"'})
                    msg = json.loads(body)
                    if "id" not in msg:
                        self.send_response(202)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    m = msg["method"]
                    if m == "initialize":
                        return self._json(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18",
                                          "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "0"}}},
                                          {"Mcp-Session-Id": "sess-1"})
                    assert self.headers.get("Mcp-Session-Id") == "sess-1"
                    if m == "tools/list":
                        return self._json(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [
                            {"name": "list_issues", "inputSchema": {"type": "object"}},
                            {"name": "create_issue", "inputSchema": {"type": "object"}}]}})
                    outer.calls.append(msg["params"])
                    text = "Issue 12: fix login" if msg["params"]["name"] == "list_issues" else "created issue 13"
                    result = {"jsonrpc": "2.0", "id": msg["id"], "result": {"content": [{"type": "text", "text": text}]}}
                    data = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/progress", "params": {}})
                            + "\n\nevent: message\ndata: " + json.dumps(result) + "\n\n").encode()
                    self.send_response(200)                      # tool calls answer as an event stream
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._json(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def expire_access_tokens(self):
        self.valid.clear()

    def stop(self):
        self.server.shutdown()
