"""Slows ping replies, and only ping replies, while the clock says slow.

It puts a four-band prio qdisc on the public interface's way out. The
priomap only ever uses the first three bands, so everything else (SSH, the
web site) goes out as before; one filter sends outgoing IPv4 ICMP, ping's
echo replies, to the fourth band, where netem adds the delay and loss.

Run as root: `python3 -m synth.shaper` (systemd runs it). It checks every
two seconds, changes tc only when slow turns on or off, and takes its qdisc
off when it stops. It removes only a qdisc that looks like its own.
"""

import signal
import subprocess
import sys
import time

from . import config

HANDLE = "1:"


def interface():
    """The interface the default route uses (eth0 on DigitalOcean)."""
    out = subprocess.check_output(["ip", "-4", "route", "show", "default"], text=True)
    words = out.split()
    if "dev" not in words:
        raise RuntimeError("no default route")
    return words[words.index("dev") + 1]


def add_commands(dev, cfg):
    netem = ["delay", cfg["PING_DELAY"]]
    if cfg.get("PING_JITTER") and cfg["PING_JITTER"] not in ("0", "0ms"):
        netem.append(cfg["PING_JITTER"])
    if cfg.get("PING_LOSS") and cfg["PING_LOSS"] not in ("0", "0%"):
        netem += ["loss", cfg["PING_LOSS"]]
    return [
        ["tc", "qdisc", "add", "dev", dev, "root", "handle", HANDLE, "prio", "bands", "4"],
        ["tc", "qdisc", "add", "dev", dev, "parent", "1:4", "handle", "40:", "netem"] + netem,
        ["tc", "filter", "add", "dev", dev, "parent", HANDLE, "protocol", "ip", "prio", "1",
         "u32", "match", "ip", "protocol", "1", "0xff", "flowid", "1:4"],
    ]


def ours(show_output):
    """True if `tc qdisc show` lists the qdisc this module adds."""
    return any(line.startswith("qdisc prio 1: root") and "bands 4" in line
               for line in show_output.splitlines())


def applied(dev):
    out = subprocess.check_output(["tc", "qdisc", "show", "dev", dev], text=True)
    return ours(out)


def remove(dev):
    if applied(dev):
        subprocess.check_call(["tc", "qdisc", "del", "dev", dev, "root"])


def apply(dev, cfg):
    remove(dev)
    try:
        for cmd in add_commands(dev, cfg):
            subprocess.check_call(cmd)
    except subprocess.CalledProcessError:
        remove(dev)
        raise


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def main():
    dev = interface()
    stopping = []
    signal.signal(signal.SIGTERM, lambda *a: stopping.append(1))
    signal.signal(signal.SIGINT, lambda *a: stopping.append(1))
    remove(dev)
    slow = False
    log("watching %s; %s" % (dev, config.window_text(config.load())))
    try:
        while not stopping:
            cfg = config.load()
            want = config.is_slow(cfg)
            if want != slow:
                if want:
                    apply(dev, cfg)
                    log("slow: ping replies +%s (jitter %s), loss %s" % (
                        cfg["PING_DELAY"], cfg["PING_JITTER"], cfg["PING_LOSS"]))
                else:
                    remove(dev)
                    log("normal")
                slow = want
            time.sleep(2)
    finally:
        remove(dev)
        log("stopped; %s is back to normal" % dev)
    return 0


if __name__ == "__main__":
    sys.exit(main())
