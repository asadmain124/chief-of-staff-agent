"""Hosted MCP servers: connect over HTTPS and sign in with OAuth in the browser. Standard library only.

Follows the MCP authorization flow: the server points to its authorization server, the app
registers itself there, the user signs in in their browser, and the app receives a token through
a one-time callback on this computer. PKCE protects the exchange. Tokens are kept in the system
keychain, one set per role and app, and are only ever sent to the server they were issued for.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets as pysecrets
import time
import urllib.error
import urllib.parse
import urllib.request

from . import secrets
from .mcp_client import PROTOCOL_VERSION, McpError

CLIENT_NAME = "Chief of Staff (local app)"


class NeedsSignIn(McpError):
    """The server wants a sign-in (or a new one)."""

    def __init__(self, message: str = "sign-in needed", www_authenticate: str = ""):
        super().__init__(message)
        self.www_authenticate = www_authenticate


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # never follow: a redirect must not carry a token to another host
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _is_loopback(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


def check_url(url: str, allow_loopback_like: str = "") -> str:
    """Only https, except a server on this computer. Endpoints found by discovery follow the same rule."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and _is_loopback(url) and (not allow_loopback_like or _is_loopback(allow_loopback_like)):
        return url
    raise McpError(f"refusing to use a non-https address: {url[:80]}")


def _origin(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _http(method: str, url: str, *, headers: dict | None = None, data: bytes | None = None, timeout: float = 30):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    try:
        return _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        return e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise McpError(f"could not reach {_origin(url)}") from e


def _get_json(url: str) -> dict | None:
    resp = _http("GET", url, headers={"Accept": "application/json"})
    if getattr(resp, "status", getattr(resp, "code", 0)) != 200:
        return None
    try:
        data = json.loads(resp.read())
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


# ------------------------------------------------------------------------------------ discovery
def discover(server_url: str, www_authenticate: str = "") -> dict:
    """Find the authorization server for an MCP server (RFC 9728, then RFC 8414 / OpenID discovery)."""
    check_url(server_url)
    origin, path = _origin(server_url), urllib.parse.urlsplit(server_url).path.rstrip("/")
    candidates = []
    m = re.search(r'resource_metadata="([^"]+)"', www_authenticate)
    if m:
        candidates.append(m.group(1))
    candidates += [f"{origin}/.well-known/oauth-protected-resource{path}", f"{origin}/.well-known/oauth-protected-resource"]
    resource_meta = None
    for c in dict.fromkeys(candidates):
        try:
            resource_meta = _get_json(check_url(c, server_url))
        except McpError:
            resource_meta = None
        if resource_meta:
            break
    issuers = (resource_meta or {}).get("authorization_servers") or [origin]   # older servers are their own authorization server
    issuer = check_url(issuers[0], server_url)
    ipath = urllib.parse.urlsplit(issuer).path.rstrip("/")
    meta = None
    for c in (f"{_origin(issuer)}/.well-known/oauth-authorization-server{ipath}",
              f"{_origin(issuer)}/.well-known/openid-configuration{ipath}", f"{issuer.rstrip('/')}/.well-known/openid-configuration"):
        meta = _get_json(c)
        if meta and meta.get("authorization_endpoint") and meta.get("token_endpoint"):
            break
        meta = None
    if meta is None:
        raise McpError("this server does not publish how to sign in (no OAuth metadata found)")
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise McpError("this server does not support PKCE, so signing in would not be safe")
    scope = re.search(r'scope="([^"]+)"', www_authenticate)
    return {
        "authorization_endpoint": check_url(meta["authorization_endpoint"], server_url),
        "token_endpoint": check_url(meta["token_endpoint"], server_url),
        "registration_endpoint": check_url(meta["registration_endpoint"], server_url) if meta.get("registration_endpoint") else "",
        "scope": scope.group(1) if scope else " ".join((resource_meta or {}).get("scopes_supported") or []),
        "resource": (resource_meta or {}).get("resource") or server_url,
    }


def register_client(registration_endpoint: str, redirect_uri: str) -> str:
    """Dynamic client registration (RFC 7591) as a public client: no client secret exists to leak."""
    body = json.dumps({"client_name": CLIENT_NAME, "redirect_uris": [redirect_uri], "grant_types": ["authorization_code", "refresh_token"],
                       "response_types": ["code"], "token_endpoint_auth_method": "none"}).encode()
    resp = _http("POST", registration_endpoint, headers={"Content-Type": "application/json", "Accept": "application/json"}, data=body)
    if getattr(resp, "status", getattr(resp, "code", 0)) not in (200, 201):
        raise McpError("the server refused to register this app; ask the provider for a client ID and enter it")
    try:
        return json.loads(resp.read())["client_id"]
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise McpError("the server's registration answer was not understood") from e


def begin_sign_in(server_url: str, redirect_uri: str, client_id: str = "", www_authenticate: str = "") -> tuple[str, dict]:
    """Returns the address to open in the browser, and what to remember until the callback arrives."""
    meta = discover(server_url, www_authenticate)
    if not client_id:
        if not meta["registration_endpoint"]:
            raise McpError("this server needs a client ID from its provider; enter it and try again")
        client_id = register_client(meta["registration_endpoint"], redirect_uri)
    verifier = pysecrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = pysecrets.token_urlsafe(32)
    query = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "resource": meta["resource"]}
    if meta["scope"]:
        query["scope"] = meta["scope"]
    sep = "&" if "?" in meta["authorization_endpoint"] else "?"
    pending = {"state": state, "verifier": verifier, "client_id": client_id, "redirect_uri": redirect_uri,
               "token_endpoint": meta["token_endpoint"], "resource": meta["resource"], "server_url": server_url,
               "started": time.time()}
    return meta["authorization_endpoint"] + sep + urllib.parse.urlencode(query), pending


def _token_request(token_endpoint: str, form: dict) -> dict:
    resp = _http("POST", token_endpoint, data=urllib.parse.urlencode(form).encode(),
                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        data = json.loads(resp.read())
    except json.JSONDecodeError:
        data = {}
    if getattr(resp, "status", getattr(resp, "code", 0)) != 200 or not isinstance(data, dict) or "access_token" not in data:
        reason = data.get("error", "sign-in was not accepted") if isinstance(data, dict) else "sign-in was not accepted"
        raise NeedsSignIn(f"the provider answered: {str(reason)[:80]}")
    return data


def finish_sign_in(pending: dict, code: str) -> dict:
    data = _token_request(pending["token_endpoint"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
        "client_id": pending["client_id"], "code_verifier": pending["verifier"], "resource": pending["resource"]})
    return _tokens(data, pending)


def _tokens(data: dict, source: dict) -> dict:
    return {"access_token": data["access_token"], "refresh_token": data.get("refresh_token") or source.get("refresh_token", ""),
            "expires_at": time.time() + float(data.get("expires_in") or 3600), "client_id": source["client_id"],
            "token_endpoint": source["token_endpoint"], "resource": source["resource"], "server_url": source["server_url"]}


# ------------------------------------------------------------------------------------ token storage
class TokenStore:
    """One token set per role and app, in the system keychain. Split into small entries because
    Windows Credential Manager limits the size of a single entry."""

    def __init__(self, role_id: str, app: str, get=None, put=None):
        self._base = f"oauth-{role_id}-{app}"
        self._get = get or secrets.get_secret
        self._put = put or secrets.set_secret

    def save(self, tokens: dict) -> None:
        self._put(f"{self._base}-access", tokens["access_token"])
        if tokens.get("refresh_token"):
            self._put(f"{self._base}-refresh", tokens["refresh_token"])
        self._put(f"{self._base}-meta", json.dumps({k: tokens[k] for k in ("expires_at", "client_id", "token_endpoint", "resource", "server_url")}))

    def load(self) -> dict | None:
        try:
            tokens = json.loads(self._get(f"{self._base}-meta"))
            tokens["access_token"] = self._get(f"{self._base}-access")
        except (secrets.SecretNotFound, KeyError, json.JSONDecodeError):
            return None
        try:
            tokens["refresh_token"] = self._get(f"{self._base}-refresh")
        except (secrets.SecretNotFound, KeyError):
            tokens["refresh_token"] = ""
        return tokens

    def signed_in(self) -> bool:
        return self.load() is not None

    def access_token(self, server_url: str, force_refresh: bool = False) -> str:
        tokens = self.load()
        if tokens is None or tokens.get("server_url") != server_url:
            raise NeedsSignIn("not signed in to this app yet")   # a token is never sent to a different server
        if force_refresh or tokens["expires_at"] - time.time() < 60:
            if not tokens["refresh_token"]:
                raise NeedsSignIn("the sign-in has expired")
            data = _token_request(tokens["token_endpoint"], {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                                             "client_id": tokens["client_id"], "resource": tokens["resource"]})
            tokens = _tokens(data, tokens)
            self.save(tokens)
        return tokens["access_token"]


# ------------------------------------------------------------------------------------ MCP over HTTP
class RemoteMcpClient:
    """MCP "Streamable HTTP" client with the same interface as the local stdio client."""

    def __init__(self, url: str, tokens: TokenStore | None = None, timeout: float = 60.0):
        self.url, self._tokens, self._timeout = check_url(url), tokens, timeout
        self._id, self._session, self._retried = 0, "", False
        self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                     "clientInfo": {"name": "chief-of-staff", "version": "0.4.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        pass

    def _headers(self, refresh: bool = False) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": PROTOCOL_VERSION}
        if self._session:
            h["Mcp-Session-Id"] = self._session
        if self._tokens is not None and (refresh or self._tokens.signed_in()):
            h["Authorization"] = f"Bearer {self._tokens.access_token(self.url, force_refresh=refresh)}"
        return h

    def _post(self, msg: dict, refresh: bool = False):
        resp = _http("POST", self.url, headers=self._headers(refresh), data=json.dumps(msg).encode(), timeout=self._timeout)
        status = getattr(resp, "status", getattr(resp, "code", 0))
        if status == 401:
            if self._tokens is not None and self._tokens.signed_in() and not refresh:
                return self._post(msg, refresh=True)     # the token may simply have expired: refresh once
            raise NeedsSignIn("this app needs you to sign in", resp.headers.get("WWW-Authenticate", ""))
        if status in (301, 302, 303, 307, 308):
            raise McpError("the server address redirects elsewhere; enter the final address")
        if status >= 400:
            raise McpError(f"the server answered {status}")
        if resp.headers.get("Mcp-Session-Id"):
            self._session = resp.headers["Mcp-Session-Id"]
        return resp

    def _request(self, method: str, params: dict) -> dict:
        self._id += 1
        resp = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        body = resp.read().decode("utf-8", "replace")
        messages = []
        if "text/event-stream" in (resp.headers.get("Content-Type") or ""):
            for event in re.split(r"\r?\n\r?\n", body):
                data = "\n".join(line[5:].lstrip() for line in event.splitlines() if line.startswith("data:"))
                if data:
                    messages.append(data)
        else:
            messages.append(body)
        for raw in messages:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and msg.get("id") == self._id:
                if "error" in msg:
                    raise McpError(f"{method}: {msg['error'].get('message', 'error')}")
                return msg.get("result", {})
        raise McpError(f"no answer to {method}")

    def list_tools(self) -> list[str]:
        return [t["name"] for t in self._request("tools/list", {}).get("tools", [])]

    def call(self, name: str, arguments: dict) -> str:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        if result.get("isError"):
            raise McpError(f"{name} failed: {text[:200]}")
        return text
