"""Settings, the slow-window clock and the manual override.

Settings live in one file (/etc/synth-site.conf, or SYNTH_CONF), as KEY=VALUE
lines. Anything missing takes the default below. The override (auto, on, off)
lives in SYNTH_STATE/mode, so `synthctl slow on` reaches the web site and the
ping shaper without restarting either.
"""

import os
import time

DEFAULTS = {
    # The clock: slow for SLOW_FOR minutes, starting SLOW_AT minutes past
    # the hour, every SLOW_EVERY minutes (which must divide 60). UTC.
    "SLOW_EVERY": "30",
    "SLOW_AT": "5",
    "SLOW_FOR": "10",
    # Ping replies while slow (tc netem syntax).
    "PING_DELAY": "250ms",
    "PING_JITTER": "40ms",
    "PING_LOSS": "5%",
    # The web site while slow, in seconds.
    "HTML_DELAY": "1.5",
    "IMAGE_DELAY": "8",
    # Where the site listens (Caddy sits in front of it).
    "LISTEN": "127.0.0.1:8080",
    # The DNS server: it answers for one name only, on DNS_LISTEN (the VM's
    # public address; setup.sh writes it) port DNS_PORT. Normally the answer is
    # DNS_ANSWER (setup.sh writes the VM's address), at once. While slow, it
    # waits DNS_DELAY seconds; from DNS_WRONG_AFTER minutes into a slow spell it
    # answers at once again, but with DNS_WRONG.
    "DNS_NAME": "track.snailmail.example",
    "DNS_LISTEN": "",
    "DNS_PORT": "53",
    "DNS_ANSWER": "",
    "DNS_WRONG": "203.0.113.66",
    "DNS_DELAY": "1.2",
    "DNS_WRONG_AFTER": "5",
    "DNS_TTL": "30",
}


def conf_path():
    return os.environ.get("SYNTH_CONF", "/etc/synth-site.conf")


def state_dir():
    return os.environ.get("SYNTH_STATE", "/var/lib/synth-site")


def load(path=None):
    """The settings: the defaults, overridden by the file if it exists."""
    cfg = dict(DEFAULTS)
    try:
        with open(path or conf_path()) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                cfg[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return cfg


def schedule(cfg):
    every, at, length = int(cfg["SLOW_EVERY"]), int(cfg["SLOW_AT"]), int(cfg["SLOW_FOR"])
    if every <= 0 or 60 % every or not 0 < length < every:
        raise ValueError("SLOW_EVERY must divide 60 and SLOW_FOR must be shorter than it")
    return every, at % every, length


def in_window(cfg, now=None):
    """True if the clock says slow at `now` (seconds since the epoch)."""
    every, at, length = schedule(cfg)
    t = time.gmtime(time.time() if now is None else now)
    return (t.tm_min - at) % every < length


def next_change(cfg, now=None):
    """The epoch second when the clock next turns slow or back to normal."""
    now = int(time.time() if now is None else now)
    t = now - now % 60 + 60
    state = in_window(cfg, now)
    for _ in range(61):
        if in_window(cfg, t) != state:
            return t
        t += 60
    raise ValueError("the clock never changes")


def minutes_into(cfg, now=None):
    """Whole minutes since the current slow spell began, or None outside one.

    With `synthctl slow on` outside the clock's spells, a spell is taken to
    start every SLOW_FOR minutes on the hour, so a demo sees each part in turn.
    """
    every, at, length = schedule(cfg)
    now = time.time() if now is None else now
    minute = time.gmtime(now).tm_min
    m = mode()
    if m == "off":
        return None
    if in_window(cfg, now):
        return (minute - at) % every
    if m == "on":
        return minute % length
    return None


def dns_phase(cfg, now=None):
    """normal, slow (late answers) or wrong (a fast, wrong answer)."""
    into = minutes_into(cfg, now)
    if into is None:
        return "normal"
    return "wrong" if into >= int(cfg["DNS_WRONG_AFTER"]) else "slow"


def window_text(cfg):
    every, at, length = schedule(cfg)
    starts = ", ".join(":%02d" % m for m in range(at, 60, every))
    return "slow for %d minutes from %s past every hour (UTC)" % (length, starts)


def mode():
    """auto (follow the clock), on (slow now) or off (never slow)."""
    try:
        with open(os.path.join(state_dir(), "mode")) as f:
            value = f.read().strip()
    except (FileNotFoundError, PermissionError):
        return "auto"
    return value if value in ("auto", "on", "off") else "auto"


def set_mode(value):
    if value not in ("auto", "on", "off"):
        raise ValueError("mode is auto, on or off")
    os.makedirs(state_dir(), exist_ok=True)
    path = os.path.join(state_dir(), "mode")
    with open(path + ".tmp", "w") as f:
        f.write(value + "\n")
    os.replace(path + ".tmp", path)


def is_slow(cfg=None, now=None):
    m = mode()
    if m == "on":
        return True
    if m == "off":
        return False
    return in_window(cfg or load(), now)
