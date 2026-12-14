"""A small DNS server for one name, slow or wrong on the slow-site clock.

It answers A queries for DNS_NAME with DNS_ANSWER. In the first part of a slow
spell it answers DNS_DELAY seconds late; from DNS_WRONG_AFTER minutes in, it
answers at once with DNS_WRONG, the way a hijacked or mistyped record looks.
Every other name is REFUSED: it is not a resolver, so it can't be used to
reach anything else, and its answers are no bigger than the questions.
"""

import ipaddress
import socket
import struct
import sys
import threading

from . import config

A, CLASS_IN = 1, 1
NOERROR, FORMERR, NXDOMAIN, REFUSED = 0, 1, 3, 5
MAX_WAITING = 200       # late answers held at once; more are dropped


def parse(packet):
    """(id, flags, name, qtype, qclass, question bytes) or None if it isn't a plain query."""
    if len(packet) < 12:
        return None
    qid, flags, qd, an, ns, ar = struct.unpack("!6H", packet[:12])
    if flags & 0x8000 or (flags >> 11) & 0xF or qd != 1:
        return None                      # a response, not QUERY, or not one question
    labels, i = [], 12
    while True:
        if i >= len(packet):
            return None
        n = packet[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 or i + 1 + n > len(packet):
            return None                  # no compression in a question
        labels.append(packet[i + 1:i + 1 + n].decode("ascii", "replace").lower())
        i += 1 + n
    if i + 4 > len(packet):
        return None
    qtype, qclass = struct.unpack("!HH", packet[i:i + 4])
    return qid, flags, ".".join(labels), qtype, qclass, packet[12:i + 4]


def answer(packet, cfg, phase):
    """The reply to one query, or None to ignore it."""
    q = parse(packet)
    if q is None:
        return None
    qid, flags, name, qtype, qclass, question = q
    rd = flags & 0x0100
    ours = name == cfg["DNS_NAME"].lower().rstrip(".") and qclass == CLASS_IN
    if not ours:
        head = struct.pack("!6H", qid, 0x8000 | rd | REFUSED, 1, 0, 0, 0)
        return head + question
    records = b""
    if qtype == A:
        addr = cfg["DNS_WRONG"] if phase == "wrong" else cfg["DNS_ANSWER"]
        records = struct.pack("!HHHIH", 0xC00C, A, CLASS_IN, int(cfg["DNS_TTL"]), 4) + \
            ipaddress.IPv4Address(addr).packed
    head = struct.pack("!6H", qid, 0x8000 | 0x0400 | rd | NOERROR, 1, 1 if records else 0, 0, 0)
    return head + question + records


def delay(cfg, phase):
    return float(cfg["DNS_DELAY"]) if phase == "slow" else 0.0


def check(cfg):
    if not cfg["DNS_LISTEN"]:
        raise SystemExit("DNS_LISTEN isn't set in %s: run setup.sh again" % config.conf_path())
    ipaddress.IPv4Address(cfg["DNS_ANSWER"])
    ipaddress.IPv4Address(cfg["DNS_WRONG"])


def serve(sock, cfg, stop=None, phase_now=None):
    phase_now = phase_now or (lambda: config.dns_phase(cfg))
    waiting = threading.BoundedSemaphore(MAX_WAITING)

    def send_later(data, addr):
        try:
            sock.sendto(data, addr)
        except OSError:
            pass
        finally:
            waiting.release()

    sock.settimeout(0.5)
    while stop is None or not stop.is_set():
        try:
            packet, addr = sock.recvfrom(512)
        except socket.timeout:
            continue
        except OSError:
            if stop is not None and stop.is_set():
                return
            raise
        phase = phase_now()
        reply = answer(packet, cfg, phase)
        if reply is None:
            continue
        wait = delay(cfg, phase) if reply[3] & 0x0F == NOERROR else 0.0
        if wait <= 0:
            try:
                sock.sendto(reply, addr)
            except OSError:
                pass
        elif waiting.acquire(blocking=False):
            t = threading.Timer(wait, send_later, (reply, addr))
            t.daemon = True
            t.start()


def main():
    cfg = config.load()
    check(cfg)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((cfg["DNS_LISTEN"], int(cfg["DNS_PORT"])))
    print("DNS: %s on %s:%s" % (cfg["DNS_NAME"], cfg["DNS_LISTEN"], cfg["DNS_PORT"]), flush=True)
    serve(sock, cfg)


if __name__ == "__main__":
    sys.exit(main())
