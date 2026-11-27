#!/usr/bin/env python3
"""
Groq key-rotation proxy for OpenCode on Termux.
Python standard library only. Binds to localhost only.
"""
import json
import os
import re
import sys
import time
import socket
import threading
import logging
from pathlib import Path
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

HOME = Path.home()
BASE = Path(__file__).resolve().parent
KEYS_FILE = BASE / "keys.json"
STATE_FILE = BASE / "state.json"
LOG_FILE = BASE / "rotator.log"
HOST = "127.0.0.1"
PORT = 28572
UPSTREAM = "https://api.groq.com/openai/v1"
MAX_ATTEMPTS = 20
CHUNK_SIZE = 64 * 1024

BASE.mkdir(parents=True, exist_ok=True)
os.umask(0o077)

logging.basicConfig(
    filename=str(LOG_FILE),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("groq-rotator")
lock = threading.RLock()
cursor = 0

def read_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as exc:
        log.error("Cannot read %s: %s", path.name, type(exc).__name__)
        return default

def write_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)

def load_keys():
    data = read_json(KEYS_FILE, {"keys": []})
    items = data.get("keys", []) if isinstance(data, dict) else []
    result = []
    for item in items:
        if isinstance(item, dict):
            kid = str(item.get("id", "")).strip()
            key = str(item.get("key", "")).strip()
            if kid and key and not key.startswith("PUT_"):
                result.append({"id": kid, "key": key})
    return result

def load_state():
    data = read_json(STATE_FILE, {})
    return data if isinstance(data, dict) else {}

def save_state(state):
    write_json(STATE_FILE, state)

def parse_duration(value):
    """Parse Groq durations such as 7.66s, 2m59.5s, 1h2m."""
    if not value:
        return 0.0
    value = str(value).strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    total = 0.0
    matches = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", value)
    if not matches:
        return 0.0
    for number, unit in matches:
        n = float(number)
        total += n / 1000 if unit == "ms" else n * {
            "s": 1, "m": 60, "h": 3600
        }[unit]
    return total

def cooldown_seconds(headers):
    # Prefer the actual exhausted dimension when Groq reports remaining quota.
    candidates = []
    rem_req = headers.get("x-ratelimit-remaining-requests")
    rem_tok = headers.get("x-ratelimit-remaining-tokens")
    if rem_req is not None and rem_req.strip() == "0":
        candidates.append(parse_duration(headers.get("x-ratelimit-reset-requests")))
    if rem_tok is not None and rem_tok.strip() == "0":
        candidates.append(parse_duration(headers.get("x-ratelimit-reset-tokens")))
    retry = parse_duration(headers.get("retry-after"))
    if retry:
        candidates.append(retry)
    usable = [x for x in candidates if x > 0]
    return min(max(usable), 86400) if usable else 60.0

def choose_keys():
    global cursor
    keys = load_keys()
    if not keys:
        return []
    state = load_state()
    now = time.time()
    with lock:
        start = cursor % len(keys)
        ordered = keys[start:] + keys[:start]
        cursor = (start + 1) % len(keys)
    available = []
    for item in ordered:
        entry = state.get(item["id"], {})
        until = float(entry.get("until", 0) or 0)
        if until <= now:
            available.append(item)
    return available

def set_key_state(key_id, until, reason):
    with lock:
        state = load_state()
        state[key_id] = {
            "until": round(until, 3),
            "reason": reason,
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        save_state(state)

def clear_key_state(key_id):
    with lock:
        state = load_state()
        if key_id in state:
            state.pop(key_id, None)
            save_state(state)

def safe_headers(headers):
    blocked = {
        "host", "content-length", "connection", "keep-alive",
        "proxy-authenticate", "proxy-authorization", "te", "trailers",
        "transfer-encoding", "upgrade", "accept-encoding",
    }
    return {k: v for k, v in headers.items() if k.lower() not in blocked}

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "GroqRotator/1.0"

    def log_message(self, fmt, *args):
        # Do not log URLs with query strings, request bodies, or credentials.
        log.info("client=%s %s", self.client_address[0], fmt % args)

    def send_json(self, code, obj):
        payload = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)
        self.close_connection = True

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/health":
            keys = load_keys()
            state = load_state()
            now = time.time()
            ready = sum(
                1 for k in keys
                if float(state.get(k["id"], {}).get("until", 0) or 0) <= now
            )
            self.send_json(200, {
                "status": "ok",
                "configured_keys": len(keys),
                "available_keys": ready,
                "upstream": "groq",
            })
            return
        self.proxy()

    def do_POST(self):
        self.proxy()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def proxy(self):
        keys = load_keys()
        if not keys:
            self.send_json(503, {
                "error": {
                    "message": "No Groq API keys configured. Add keys to ~/.config/groq-rotator/keys.json",
                    "type": "rotator_unconfigured"
                }
            })
            return

        path = self.path.split("#", 1)[0]
        if path.startswith("/v1/"):
            path = path[3:]
        elif path == "/v1":
            path = "/"
        target = UPSTREAM + (path if path.startswith("/") else "/" + path)

        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length) if length else None
        method = self.command.upper()
        incoming = safe_headers(self.headers)

        attempts = 0
        last_status = 503
        last_body = b'{"error":{"message":"All configured keys are unavailable"}}'
        last_headers = {}

        for key in choose_keys()[:MAX_ATTEMPTS]:
            attempts += 1
            req_headers = dict(incoming)
            req_headers["Authorization"] = "Bearer " + key["key"]
            req_headers["Accept-Encoding"] = "identity"
            req = Request(target, data=body, headers=req_headers, method=method)

            try:
                response = urlopen(req, timeout=300)
                clear_key_state(key["id"])
                self.send_response(response.status)
                for name, value in response.headers.items():
                    low = name.lower()
                    if low not in {
                        "connection", "transfer-encoding", "content-length",
                        "content-encoding", "keep-alive"
                    }:
                        self.send_header(name, value)
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while True:
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
                response.close()
                log.info("request succeeded key=%s attempts=%d path=%s",
                         key["id"], attempts, path.split("?", 1)[0])
                return

            except HTTPError as exc:
                last_status = exc.code
                last_headers = exc.headers
                last_body = exc.read()
                exc.close()

                if exc.code == 429:
                    delay = cooldown_seconds(last_headers)
                    set_key_state(key["id"], time.time() + delay, "rate_limit")
                    log.warning("rate limit key=%s cooldown=%.1fs", key["id"], delay)
                    continue

                if exc.code in (401, 403):
                    set_key_state(key["id"], time.time() + 3600, "auth_or_permission")
                    log.warning("auth/permission rejection key=%s status=%s",
                                key["id"], exc.code)
                    continue

                # Other errors are likely model/request errors, not exhausted keys.
                self.send_upstream_error(exc.code, last_headers, last_body)
                return

            except (URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
                log.error("upstream network error type=%s", type(exc).__name__)
                self.send_json(502, {
                    "error": {
                        "message": "Could not reach Groq. This is a network/transport error; no key was disabled.",
                        "type": "upstream_connection_error"
                    }
                })
                return
            except BrokenPipeError:
                return
            except Exception as exc:
                log.exception("unexpected proxy error: %s", type(exc).__name__)
                self.send_json(502, {
                    "error": {"message": "Internal proxy error", "type": "proxy_error"}
                })
                return

        # All keys were rate-limited or rejected.
        try:
            parsed = json.loads(last_body.decode("utf-8", "replace"))
            detail = parsed.get("error", {}).get("message", "All keys unavailable")
        except Exception:
            detail = "All configured Groq keys are currently unavailable"
        self.send_json(503, {
            "error": {
                "message": f"Groq Rotator: no usable key remains. Last upstream status={last_status}. Detail: {detail}",
                "type": "all_keys_unavailable",
                "attempts": attempts
            }
        })

    def send_upstream_error(self, status, headers, body):
        self.send_response(status)
        for name, value in (headers.items() if headers else []):
            if name.lower() not in {
                "connection", "transfer-encoding", "content-length", "keep-alive"
            }:
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)
        self.close_connection = True

def main():
    if not KEYS_FILE.exists():
        write_json(KEYS_FILE, {"keys": []})
    if not STATE_FILE.exists():
        write_json(STATE_FILE, {})
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"Cannot bind {HOST}:{PORT}: {exc}", file=sys.stderr)
        return 1
    server.daemon_threads = True
    print(f"Groq Rotator listening at http://{HOST}:{PORT}")
    print(f"Keys file: {KEYS_FILE}")
    print("Health check: http://127.0.0.1:28572/health")
    print("Press Ctrl+C to stop.")
    log.info("server started host=%s port=%s", HOST, PORT)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        log.info("server stopped")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
