import calendar
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

import socket

from synth import ask, config, ctl, dns, shaper, site


def at(hh, mm, ss=0):
    """An epoch second on a fixed day at hh:mm:ss UTC."""
    return calendar.timegm((2026, 12, 14, hh, mm, ss, 0, 0, 0))


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = {k: os.environ.get(k) for k in ("SYNTH_CONF", "SYNTH_STATE")}
        os.environ["SYNTH_CONF"] = os.path.join(self.tmp.name, "synth.conf")
        os.environ["SYNTH_STATE"] = os.path.join(self.tmp.name, "state")

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def write_conf(self, text):
        with open(os.environ["SYNTH_CONF"], "w") as f:
            f.write(text)


class ClockTest(Env):
    def test_default_window(self):
        cfg = config.load()
        slow = [m for m in range(60) if config.in_window(cfg, at(9, m))]
        self.assertEqual(slow, list(range(5, 15)) + list(range(35, 45)))

    def test_next_change(self):
        cfg = config.load()
        self.assertEqual(config.next_change(cfg, at(9, 2, 30)), at(9, 5))
        self.assertEqual(config.next_change(cfg, at(9, 5)), at(9, 15))
        self.assertEqual(config.next_change(cfg, at(9, 50)), at(10, 5))

    def test_file_overrides_defaults(self):
        self.write_conf("# comment\nSLOW_EVERY=60\nSLOW_AT=50\nSLOW_FOR='20'\n")
        cfg = config.load()
        self.assertTrue(config.in_window(cfg, at(9, 55)))
        self.assertTrue(config.in_window(cfg, at(10, 9)))
        self.assertFalse(config.in_window(cfg, at(10, 10)))
        self.assertEqual(cfg["PING_DELAY"], "250ms")

    def test_bad_clock(self):
        for text in ("SLOW_EVERY=25\n", "SLOW_FOR=30\n", "SLOW_FOR=0\n"):
            self.write_conf(text)
            with self.assertRaises(ValueError):
                config.schedule(config.load())

    def test_window_text(self):
        self.assertEqual(config.window_text(config.load()),
                         "slow for 10 minutes from :05, :35 past every hour (UTC)")

    def test_mode_overrides_clock(self):
        cfg = config.load()
        self.assertEqual(config.mode(), "auto")
        self.assertFalse(config.is_slow(cfg, at(9, 0)))
        config.set_mode("on")
        self.assertTrue(config.is_slow(cfg, at(9, 0)))
        config.set_mode("off")
        self.assertFalse(config.is_slow(cfg, at(9, 6)))
        config.set_mode("auto")
        self.assertTrue(config.is_slow(cfg, at(9, 6)))
        with self.assertRaises(ValueError):
            config.set_mode("fast")


class ShaperTest(Env):
    def test_commands_send_only_icmp_to_netem(self):
        cmds = shaper.add_commands("eth0", config.load())
        self.assertEqual(cmds[0], "tc qdisc add dev eth0 root handle 1: prio bands 4".split())
        self.assertEqual(cmds[1], "tc qdisc add dev eth0 parent 1:4 handle 40: netem "
                                  "delay 250ms 40ms loss 5%".split())
        self.assertIn("protocol 1 0xff flowid 1:4", " ".join(cmds[2]))

    def test_no_loss_no_jitter(self):
        self.write_conf("PING_JITTER=0\nPING_LOSS=0%\n")
        cmd = shaper.add_commands("eth0", config.load())[1]
        self.assertEqual(cmd[-3:], ["netem", "delay", "250ms"])

    def test_ours(self):
        self.assertTrue(shaper.ours(
            "qdisc prio 1: root refcnt 2 bands 4 priomap 1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1\n"
            "qdisc netem 40: parent 1:4 limit 1000 delay 250ms\n"))
        self.assertFalse(shaper.ours("qdisc fq_codel 0: root refcnt 2 limit 10240p\n"))
        self.assertFalse(shaper.ours("qdisc prio 1: root refcnt 2 bands 3 priomap 1 2 2\n"))


class SiteTest(Env):
    def setUp(self):
        super().setUp()
        self.slept = []

        class H(site.Handler):
            sleep = staticmethod(self.slept.append)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.headers, r.read()

    def test_every_file_is_served(self):
        for path in site.FILES:
            code, headers, body = self.get(path)
            self.assertEqual(code, 200, path)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertTrue(body)

    def test_page_uses_only_its_own_files(self):
        _, _, body = self.get("/")
        html = body.decode()
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        for ref in ("/style.css", "/img/tracking-map.svg", "/img/logo.svg"):
            self.assertIn(ref, html)

    def test_fast_when_normal(self):
        config.set_mode("off")
        self.get("/")
        self.get("/img/tracking-map.svg")
        self.assertEqual(self.slept, [])

    def test_slow_page_and_map_only(self):
        config.set_mode("on")
        self.get("/")
        self.get("/img/tracking-map.svg")
        self.get("/img/van.svg")
        self.get("/style.css")
        self.get("/health")
        self.assertEqual(self.slept, [1.5, 8.0])

    def test_status_and_404(self):
        config.set_mode("on")
        _, _, body = self.get("/status")
        info = json.loads(body)
        self.assertTrue(info["slow"])
        self.assertEqual(info["mode"], "on")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/nope")
        self.assertEqual(e.exception.code, 404)


class CtlTest(Env):
    def test_slow_modes(self):
        out = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(out):
            self.assertEqual(ctl.main(["slow", "on"]), 0)
        self.assertEqual(config.mode(), "on")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ctl.main(["slow", "maybe"]), 2)
        self.assertEqual(config.mode(), "on")


class DnsPhaseTest(Env):
    def test_normal_slow_then_wrong(self):
        cfg = config.load()
        self.assertEqual(config.dns_phase(cfg, at(10, 4, 59)), "normal")
        self.assertEqual(config.dns_phase(cfg, at(10, 5)), "slow")
        self.assertEqual(config.dns_phase(cfg, at(10, 9, 59)), "slow")
        self.assertEqual(config.dns_phase(cfg, at(10, 10)), "wrong")
        self.assertEqual(config.dns_phase(cfg, at(10, 14, 59)), "wrong")
        self.assertEqual(config.dns_phase(cfg, at(10, 15)), "normal")
        self.assertEqual(config.dns_phase(cfg, at(10, 40)), "wrong")

    def test_override(self):
        cfg = config.load()
        config.set_mode("off")
        self.assertEqual(config.dns_phase(cfg, at(10, 7)), "normal")
        config.set_mode("on")
        self.assertEqual(config.dns_phase(cfg, at(10, 22)), "slow")    # 22 % 10 = 2
        self.assertEqual(config.dns_phase(cfg, at(10, 27)), "wrong")


class DnsTest(Env):
    def setUp(self):
        super().setUp()
        self.write_conf("DNS_LISTEN=127.0.0.1\nDNS_PORT=0\nDNS_ANSWER=198.51.100.7\nDNS_DELAY=0.3\n")
        self.cfg = config.load()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.cfg["DNS_PORT"] = str(self.port)
        import threading
        self.stop = threading.Event()
        self.phase = "normal"
        self.thread = threading.Thread(target=dns.serve, args=(self.sock, self.cfg, self.stop, lambda: self.phase),
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.stop.set()
        self.thread.join(2)
        self.sock.close()
        super().tearDown()

    def ask(self, name="track.snailmail.example"):
        return ask.ask("127.0.0.1", name, self.port, timeout=2)

    def test_normal_answer_is_fast(self):
        took, rcode, addrs = self.ask()
        self.assertEqual((rcode, addrs), (0, ["198.51.100.7"]))
        self.assertLess(took, 0.25)

    def test_case_and_trailing_dot(self):
        self.assertEqual(self.ask("Track.SnailMail.Example.")[2], ["198.51.100.7"])

    def test_other_names_refused(self):
        took, rcode, addrs = self.ask("example.com")
        self.assertEqual((rcode, addrs), (dns.REFUSED, []))

    def test_slow_then_wrong(self):
        self.phase = "slow"
        took, rcode, addrs = self.ask()
        self.assertGreaterEqual(took, 0.3)
        self.assertEqual(addrs, ["198.51.100.7"])
        self.phase = "wrong"
        took, rcode, addrs = self.ask()
        self.assertLess(took, 0.25)
        self.assertEqual(addrs, ["203.0.113.66"])
        self.phase = "slow"
        took, rcode, addrs = self.ask("example.com")         # a refusal is never late
        self.assertEqual(rcode, dns.REFUSED)
        self.assertLess(took, 0.25)

    def test_answer_shapes(self):
        q = ask.query("track.snailmail.example", 77)
        wrong = dns.answer(q, self.cfg, "wrong")
        self.assertEqual(wrong[:2], b"\x00\x4d")
        self.assertEqual(wrong[-4:], bytes([203, 0, 113, 66]))
        aaaa = q[:-4] + b"\x00\x1c\x00\x01"
        reply = dns.answer(aaaa, self.cfg, "normal")
        self.assertEqual(reply[3] & 0x0F, dns.NOERROR)
        self.assertEqual(reply[6:8], b"\x00\x00")          # no address for AAAA
        self.assertIsNone(dns.answer(b"\x00\x01", self.cfg, "normal"))
        self.assertIsNone(dns.answer(wrong, self.cfg, "normal"))   # a response, not a query
        self.assertLessEqual(len(dns.answer(q, self.cfg, "normal")), len(q) + 16)


if __name__ == "__main__":
    unittest.main()
