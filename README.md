# site_for_synth

A public test target for Kentik synthetic tests that gets slow on a clock. It runs on one small VM:

- **Snail Mail Express**, a made-up courier's web page. While slow, the page waits 1.5 seconds and its tracking map waits 8 seconds; everything else stays fast.
- **Ping** to the VM's address. While slow, ping replies get 250 ms more delay (±40 ms) and 5% loss. Nothing else on the VM slows down, so SSH and the site's other files stay fast.
- **DNS** for one name, `track.snailmail.example`, asked of the VM directly (UDP 53). Normally it answers at once with the VM's own address. For the first five minutes of a slow spell it answers 1.2 seconds late; for the last five it answers at once, but with a different address (203.0.113.66), the way a hijacked or mistyped record looks. It answers for no other name (REFUSED), so it can't be used as a resolver.

By default it is slow for ten minutes from :05 and :35 past every hour (UTC), so a test shows the same rhythm as the course's lab cases: normal, slow for ten minutes, normal again.

Built for Brian's Kentik training course (Dec 14, 2026): the students' lab hosts can't be reached from the internet, so this gives Kentik's global agents, and the students' private agents, something real to test.

## Set it up

1. Create a VM: Ubuntu 24.04, the smallest size, any region, with your SSH key. On DigitalOcean that is a basic Droplet; any cloud works.
2. SSH in and run:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/briandav22/site_for_synth/main/setup.sh | sudo bash
   ```

3. It ends by printing the site's address, such as `https://203-0-113-5.sslip.io/`. Open it once: Caddy fetches the HTTPS certificate on the first visit, which can take a minute.

Run the same command again at any time to update. It keeps your settings.

**HTTPS:** `<ip-with-dashes>.sslip.io` is a free name that points at the VM's own address, so no domain is needed, and Caddy gets and renews a Let's Encrypt certificate for it. To use your own domain, point it at the VM and run setup with `NAME`:

```bash
curl -fsSL https://raw.githubusercontent.com/briandav22/site_for_synth/main/setup.sh | sudo NAME=slow.example.com bash
```

## The tests to make in Kentik

| Test | Target | What it shows when slow |
|---|---|---|
| Network (ping) | the VM's address | latency up about 250 ms, jitter, some loss |
| HTTP | `https://<name>/` | the page takes about 1.5 s more |
| Page load | `https://<name>/` | the page takes about 10 s more, and one file, the tracking map, holds it up |
| HTTP (control) | `https://<name>/health` | nothing: it never slows, so it shows the server is fine |
| DNS, asking a server | server: the VM's address; name: `track.snailmail.example`, A record; **Allowed DNS Results**: the VM's address | answers late for five minutes, then the wrong address for five, which **Allowed DNS Results** marks unhealthy |

Kentik SE team: confirm the test type names and what the page load test's results show for each file. The DNS row uses the field names on kb.kentik.com's Test Settings Reference (updated Jul 2, 2026, as Brian pasted it on Dec 14, 2026).

To ask the DNS server yourself, from the VM: `cd /opt/site_for_synth && python3 -m synth.ask`. From anywhere with `dig`: `dig @<the VM's address> track.snailmail.example`.

## While teaching

```bash
synthctl status
```

Shows what the clock says, when it next changes, and whether ping is being slowed right now. `https://<name>/status` shows the same in a browser.

```bash
sudo synthctl slow on
```

Makes it slow now, for a demo. `sudo synthctl slow off` keeps it fast; `sudo synthctl slow auto` goes back to the clock.

## Settings

`/etc/synth-site.conf`; after a change, `sudo systemctl restart synth-shaper synth-site synth-dns`. With `sudo synthctl slow on` outside the clock's spells, DNS takes a spell to start every ten minutes on the hour, so it's late from :00 to :05, wrong from :05 to :10, and so on.

| Setting | Default | Meaning |
|---|---|---|
| `SLOW_EVERY` | 30 | minutes between slow spells (must divide 60) |
| `SLOW_AT` | 5 | minutes past the hour the first one starts |
| `SLOW_FOR` | 10 | minutes each one lasts |
| `PING_DELAY`, `PING_JITTER`, `PING_LOSS` | 250ms, 40ms, 5% | added to ping replies (tc netem) |
| `HTML_DELAY`, `IMAGE_DELAY` | 1.5, 8 | seconds the page and the tracking map wait |
| `DNS_NAME` | track.snailmail.example | the one name the DNS server answers for |
| `DNS_LISTEN`, `DNS_ANSWER` | the VM's address | where it listens, and its normal answer (`setup.sh` writes both) |
| `DNS_DELAY` | 1.2 | seconds late, early in a slow spell |
| `DNS_WRONG_AFTER`, `DNS_WRONG` | 5, 203.0.113.66 | minutes into a slow spell when the answer turns wrong, and the wrong answer |

## How it works

- `synth/site.py`: the web site (Python standard library), on 127.0.0.1:8080 behind Caddy. Every file is sent with `Cache-Control: no-store`, so every test reaches the server.
- `synth/shaper.py`: slows ping replies. It puts a four-band `prio` qdisc on the public interface; normal traffic only ever uses the first three bands, and one filter sends outgoing IPv4 ICMP to the fourth, where `netem` adds the delay and loss. It removes the qdisc when the slow spell ends or the service stops.
- `synth/dns.py`: the DNS server (Python standard library), on the VM's address, UDP 53, as a service with only the right to use a low port. Late answers wait on a timer, at most 200 at once. `synth/ask.py` asks it, for checking.
- `synth/config.py`: the settings, the clock and the override.
- `systemd/`: the two services. `setup.sh` installs everything in `/opt/site_for_synth`.

Only IPv4 ping is slowed. The VM keeps no firewall of its own; it listens on SSH (22), HTTP (80), HTTPS (443) and DNS (UDP 53).

## Check a change

```bash
python3 -m unittest discover -s tests -t .
```

The tests cover the clock, the override, the tc commands, the site's delays and the DNS server's answers. The ping slowing itself needs root and the kernel's `sch_prio` and `sch_netem` modules, so check it on the VM: `ping` the address from your laptop and run `sudo synthctl slow on`, then `slow auto`.

## Remove it

```bash
sudo systemctl disable --now synth-site synth-shaper synth-dns
```

The shaper takes its qdisc off when it stops. Then delete the VM.
