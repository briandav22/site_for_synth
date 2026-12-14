"""Ask a DNS server for the slow site's name, to check it: python3 -m synth.ask [server]."""

import random
import socket
import struct
import sys
import time

from . import config


def query(name, qid):
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.rstrip(".").split(".")) + b"\0"
    return struct.pack("!6H", qid, 0x0100, 1, 0, 0, 0) + q + struct.pack("!HH", 1, 1)


def ask(server, name, port=53, timeout=3.0):
    """(seconds, rcode, [addresses]) for one A query."""
    qid = random.randrange(65536)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t = time.time()
        s.sendto(query(name, qid), (server, port))
        while True:
            data = s.recv(512)
            if struct.unpack("!H", data[:2])[0] == qid:
                break
        took = time.time() - t
    finally:
        s.close()
    rcode = data[3] & 0x0F
    ancount = struct.unpack("!H", data[6:8])[0]
    i = 12
    while data[i]:
        i += 1 + data[i]
    i += 5
    addrs = []
    for _ in range(ancount):
        i += 2                                   # the name (a pointer)
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[i:i + 10])
        i += 10
        if rtype == 1 and rdlen == 4:
            addrs.append(socket.inet_ntoa(data[i:i + 4]))
        i += rdlen
    return took, rcode, addrs


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    cfg = config.load()
    server = args[0] if args else (cfg["DNS_LISTEN"] or "127.0.0.1")
    took, rcode, addrs = ask(server, cfg["DNS_NAME"], int(cfg["DNS_PORT"]))
    print("%s from %s: %s in %.0f ms (rcode %d)" % (
        cfg["DNS_NAME"], server, ", ".join(addrs) or "no address", took * 1000, rcode))
    return 0 if rcode == 0 and addrs else 1


if __name__ == "__main__":
    sys.exit(main())
