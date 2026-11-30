"""Request checks and security headers for the wristband backend.

The server only listens on 127.0.0.1, but the nurse's browser can still be tricked by other
web pages, and other programs on the laptop can reach the port. These checks stop that:

- Host check: only "127.0.0.1", "localhost" or "[::1]". Blocks DNS rebinding, where a web page
  re-points its own domain at 127.0.0.1 to read patient data.
- Origin / Sec-Fetch-Site check on every request that changes something (POST, PUT, ...):
  a request sent by another web site is refused (stops cross-site form posts, for example a
  hidden page acknowledging critical alerts).
- JSON only: a request with a body must be application/json. Plain HTML forms cannot send that
  to another site without the browser's permission check.
- Size limit: request bodies above MAX_BODY bytes are refused.
- Ingest token: /api/ingest needs the secret in backend/ingest_token.txt (created on first start,
  read by gateway.py and simulate.py), so other programs cannot inject fake vitals.
- Security headers on every response (Content-Security-Policy and friends), and no caching of
  /api/ responses (patient data).
"""
import hmac
import os
import secrets
from pathlib import Path

from starlette.responses import JSONResponse

ROOT = Path(__file__).resolve().parent
TOKEN_FILE = Path(os.environ.get("WRISTBAND_TOKEN_FILE", ROOT / "ingest_token.txt"))
TOKEN_HEADER = "x-wristband-token"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
MAX_BODY = 64 * 1024
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       "form-action 'self'")
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), usb=(), bluetooth=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def load_token() -> str:
    """The shared ingest secret. Created with 256 random bits on first use."""
    try:
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(tok) >= 32:
            return tok
    except FileNotFoundError:
        pass
    tok = secrets.token_hex(32)
    TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
    return tok


def _hostname(value: str) -> str:
    """'127.0.0.1:8000' -> '127.0.0.1', '[::1]:8000' -> '[::1]'."""
    value = value.strip().lower()
    if value.startswith("["):
        return value.split("]")[0] + "]"
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _origin_ok(origin: str) -> bool:
    if origin == "null":                       # sandboxed iframes, file:// pages
        return False
    if not origin.startswith("http://"):
        return False
    return _hostname(origin[len("http://"):].split("/")[0]) in ALLOWED_HOSTS


def refuse(status: int, detail: str):
    return JSONResponse({"detail": detail}, status_code=status, headers=HEADERS)


async def check_request(request, call_next, token: str):
    h = request.headers
    if _hostname(h.get("host", "")) not in ALLOWED_HOSTS:
        return refuse(400, "Invalid host")
    if request.method in UNSAFE:
        origin = h.get("origin")
        if origin is not None and not _origin_ok(origin):
            return refuse(403, "Cross-site request refused")
        if h.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return refuse(403, "Cross-site request refused")
        length = h.get("content-length")
        try:
            n = int(length) if length is not None else 0
        except ValueError:
            return refuse(400, "Bad Content-Length")
        if n > MAX_BODY or (length is None and h.get("transfer-encoding")):
            return refuse(413, "Request too large")
        if n > 0 and h.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return refuse(415, "Only application/json is accepted")
        if request.url.path == "/api/ingest" and not hmac.compare_digest(
                h.get(TOKEN_HEADER, "").encode(), token.encode()):
            return refuse(401, "Missing or wrong ingest token")
    response = await call_next(request)
    for k, v in HEADERS.items():
        response.headers.setdefault(k, v)
    # Patient data must not stay in the browser cache; the dashboard files only revalidate.
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    return response
