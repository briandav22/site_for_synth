#!/usr/bin/env bash
# Sets up the slow test site on a fresh Ubuntu VM (24.04), or updates it.
#
#   curl -fsSL https://raw.githubusercontent.com/briandav22/site_for_synth/main/setup.sh | sudo bash
#
# Optional: NAME=site.example.com to use your own DNS name (point it at the
# VM first); otherwise the site is <ip-with-dashes>.sslip.io. Run it again
# at any time to update: it pulls the latest code and keeps your settings.
set -euo pipefail

REPO=${REPO:-https://github.com/briandav22/site_for_synth.git}
BRANCH=${BRANCH:-main}
DIR=/opt/site_for_synth
CONF=/etc/synth-site.conf

if [ "$(id -u)" != 0 ]; then
  echo "Run it as root: sudo bash setup.sh" >&2
  exit 1
fi

echo "== Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q git python3 caddy iproute2 curl ca-certificates

echo "== Kernel modules for slowing ping (prio, netem)"
if ! modprobe -q sch_prio || ! modprobe -q sch_netem; then
  apt-get install -y -q "linux-modules-extra-$(uname -r)" || true
  modprobe sch_prio && modprobe sch_netem
fi
printf 'sch_prio\nsch_netem\n' > /etc/modules-load.d/synth-site.conf

echo "== Code in $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q --depth 1 origin "$BRANCH"
  git -C "$DIR" checkout -q -B "$BRANCH" FETCH_HEAD
else
  git clone -q --depth 1 --branch "$BRANCH" "$REPO" "$DIR"
fi

echo "== The VM's public address"
IP=${IP:-$(curl -fsS --max-time 3 http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address 2>/dev/null || true)}
if [ -z "$IP" ]; then
  IP=$(ip -4 route get 192.0.2.1 | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}')
fi
NAME=${NAME:-$(echo "$IP" | tr . -).sslip.io}
echo "   $IP, served as https://$NAME"

echo "== Settings in $CONF"
if [ ! -f "$CONF" ]; then
  cat > "$CONF" <<'EOF'
# The slow-site clock and how slow it gets. Change a value, then
#   sudo systemctl restart synth-shaper synth-site
# The clock: slow for SLOW_FOR minutes from SLOW_AT past, every SLOW_EVERY minutes (UTC).
SLOW_EVERY=30
SLOW_AT=5
SLOW_FOR=10
# Ping replies while slow (tc netem).
PING_DELAY=250ms
PING_JITTER=40ms
PING_LOSS=5%
# The web page and its tracking map while slow, in seconds.
HTML_DELAY=1.5
IMAGE_DELAY=8
EOF
  echo "   written"
else
  echo "   kept as it was"
fi
if ! grep -q '^DNS_LISTEN=' "$CONF"; then
  cat >> "$CONF" <<EOF
# The DNS server: one name, its answer, and while slow a late answer for
# DNS_WRONG_AFTER minutes, then a fast wrong one. Restart synth-dns after a change.
DNS_NAME=track.snailmail.example
DNS_LISTEN=$IP
DNS_ANSWER=$IP
DNS_WRONG=203.0.113.66
DNS_DELAY=1.2
DNS_WRONG_AFTER=5
EOF
  echo "   DNS settings added"
fi
chmod 644 "$CONF"
mkdir -p /var/lib/synth-site
[ -f /var/lib/synth-site/mode ] || echo auto > /var/lib/synth-site/mode
chmod 755 /var/lib/synth-site
chmod 644 /var/lib/synth-site/mode

echo "== Caddy (HTTPS from Let's Encrypt, in front of the site)"
if [ -f /etc/caddy/Caddyfile ] && ! grep -q "site_for_synth" /etc/caddy/Caddyfile; then
  cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-synth
fi
cat > /etc/caddy/Caddyfile <<EOF
# Written by site_for_synth's setup.sh; run it again rather than editing.
$NAME {
	reverse_proxy 127.0.0.1:8080
}

# Plain HTTP by address, for tests that don't use the name.
http://$IP {
	reverse_proxy 127.0.0.1:8080
}
EOF

echo "== Services"
install -m 644 "$DIR/systemd/synth-site.service" /etc/systemd/system/
install -m 644 "$DIR/systemd/synth-shaper.service" /etc/systemd/system/
install -m 644 "$DIR/systemd/synth-dns.service" /etc/systemd/system/
ln -sf "$DIR/synthctl" /usr/local/bin/synthctl
systemctl daemon-reload
systemctl enable -q synth-site synth-shaper synth-dns caddy
systemctl restart synth-site synth-shaper synth-dns
systemctl reload caddy 2>/dev/null || systemctl restart caddy

echo "== Check"
ok=1
for i in 1 2 3 4 5; do
  if curl -fsS --max-time 2 http://127.0.0.1:8080/health >/dev/null 2>&1; then ok=0; break; fi
  sleep 1
done
if [ "$ok" != 0 ]; then
  echo "   the site didn't answer; see: journalctl -u synth-site -n 30" >&2
  exit 1
fi
echo "   site answers"
systemctl is-active -q synth-shaper && echo "   ping shaper running" || echo "   ping shaper NOT running: journalctl -u synth-shaper -n 30" >&2
sleep 1
if (cd "$DIR" && python3 -m synth.ask "$IP" >/dev/null 2>&1); then
  echo "   DNS answers"
else
  echo "   DNS didn't answer: journalctl -u synth-dns -n 30" >&2
fi

cat <<EOF

Done.

  Web site     https://$NAME/        (and http://$IP/)
  Control      https://$NAME/health  never slow
  Instructor   https://$NAME/status  what the clock is doing
  Ping target  $IP
  DNS          ask $IP for track.snailmail.example (A record)

  $(cd "$DIR" && python3 -c 'from synth import config; print(config.window_text(config.load()).capitalize())')

  synthctl status      see it from here
  sudo synthctl slow on    slow now, for a demo   (slow auto to go back)

Caddy fetches the certificate the first time someone opens https://$NAME;
that can take a minute. If it fails: journalctl -u caddy -n 50
EOF
