"""The web site: a made-up courier whose tracking map loads slowly on the clock.

While slow, the page itself waits HTML_DELAY seconds and the tracking map
(/img/tracking-map.svg) waits IMAGE_DELAY; everything else stays fast. An
HTTP test of / sees the page slow down; a page load test sees one picture
holding the page up. /health never slows, so it makes a good control test.
/status says what the clock is doing, for the instructor.

Run: `python3 -m synth.site` (systemd runs it). Caddy sits in front of it
and handles HTTPS.
"""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/img/logo.svg": ("img/logo.svg", "image/svg+xml"),
    "/img/tracking-map.svg": ("img/tracking-map.svg", "image/svg+xml"),
    "/img/van.svg": ("img/van.svg", "image/svg+xml"),
    "/img/scenic.svg": ("img/scenic.svg", "image/svg+xml"),
    "/img/gentle.svg": ("img/gentle.svg", "image/svg+xml"),
    "/favicon.ico": ("img/logo.svg", "image/svg+xml"),
}

# How long each path waits while slow: the setting's name.
SLOW_PATHS = {
    "/": "HTML_DELAY",
    "/index.html": "HTML_DELAY",
    "/img/tracking-map.svg": "IMAGE_DELAY",
}


def delay_for(path, cfg, slow):
    if not slow or path not in SLOW_PATHS:
        return 0.0
    return max(0.0, float(cfg[SLOW_PATHS[path]]))


def status(cfg, now=None):
    now = time.time() if now is None else now
    change = config.next_change(cfg, now)
    return {
        "slow": config.is_slow(cfg, now),
        "mode": config.mode(),
        "clock": config.window_text(cfg),
        "clock_slow": config.in_window(cfg, now),
        "clock_changes_at": time.strftime("%H:%M UTC", time.gmtime(change)),
        "now": time.strftime("%H:%M:%S UTC", time.gmtime(now)),
        "ping_when_slow": "+%s (jitter %s), loss %s" % (
            cfg["PING_DELAY"], cfg["PING_JITTER"], cfg["PING_LOSS"]),
        "web_when_slow": "/ waits %ss, /img/tracking-map.svg waits %ss" % (
            cfg["HTML_DELAY"], cfg["IMAGE_DELAY"]),
        "dns_now": config.dns_phase(cfg, now),
        "dns": "%s is %s; while slow, %ss late for %s minutes, then %s" % (
            cfg["DNS_NAME"], cfg["DNS_ANSWER"] or "(not set)", cfg["DNS_DELAY"],
            cfg["DNS_WRONG_AFTER"], cfg["DNS_WRONG"]),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "SnailMail/1.0"
    sleep = staticmethod(time.sleep)

    def do_GET(self):
        self.answer(body=True)

    def do_HEAD(self):
        self.answer(body=False)

    def answer(self, body):
        path = self.path.split("?", 1)[0]
        cfg = config.load()
        if path == "/health":
            return self.send(200, b"ok\n", "text/plain; charset=utf-8", body)
        if path == "/status":
            data = json.dumps(status(cfg), indent=2).encode() + b"\n"
            return self.send(200, data, "application/json", body)
        if path not in FILES:
            return self.send(404, b"Not here. Still looking.\n", "text/plain; charset=utf-8", body)
        name, ctype = FILES[path]
        with open(os.path.join(STATIC, name), "rb") as f:
            data = f.read()
        wait = delay_for(path, cfg, config.is_slow(cfg))
        if wait:
            self.sleep(wait)
        self.send(200, data, ctype, body)

    def send(self, code, data, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # Every test should reach this server, never a cache.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(data)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.headers.get("X-Forwarded-For", self.client_address[0]),
                                      fmt % args))


def main():
    host, port = config.load()["LISTEN"].rsplit(":", 1)
    server = ThreadingHTTPServer((host, int(port)), Handler)
    server.daemon_threads = True
    print("listening on %s:%s" % (host, port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
