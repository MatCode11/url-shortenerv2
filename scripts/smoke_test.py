"""Smoke test for a running stack:  python scripts/smoke_test.py [base_url]

Creates a throwaway account and link, so only point it at a test stack.
Uses only the standard library.
"""
import json
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
TARGET = "https://example.com/smoke"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # we want to inspect the 302 itself


opener = urllib.request.build_opener(NoRedirect)


def call(path, *, body=None, form=None, token=None):
    headers, data = {}, None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = opener.open(urllib.request.Request(BASE + path, data, headers), timeout=10)
    except urllib.error.HTTPError as error:
        response = error  # 3xx and 4xx/5xx arrive here, with the same attributes
    with response:
        return response.status, response.headers, response.read()


def check(label, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        sys.exit(f"{label} failed: {detail}")


def wait_until(probe, seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            result = probe()
        except OSError:  # the server is not accepting connections yet
            result = None
        if result or time.monotonic() > deadline:
            return result
        time.sleep(1)


check("API is healthy", wait_until(lambda: json.loads(call("/health")[2])["status"] == "ok", 60))

account = {"email": f"smoke-{secrets.token_hex(4)}@example.com", "password": secrets.token_urlsafe(12)}
status, _, raw = call("/auth/register", body=account)
check("register", status == 201, raw)

status, _, raw = call("/auth/login", form={"username": account["email"], "password": account["password"]})
check("log in", status == 200, raw)
token = json.loads(raw)["access_token"]

status, _, raw = call("/links", body={"long_url": TARGET}, token=token)
check("create link", status == 201, raw)
code = json.loads(raw)["short_code"]

status, headers, raw = call(f"/{code}")
check("redirect", status == 302 and headers["location"] == TARGET, f"{status} {raw}")


def click_saved():
    return json.loads(call(f"/links/{code}/stats", token=token)[2])["total_clicks"] == 1


check("worker saved the click", wait_until(click_saved, 30))
