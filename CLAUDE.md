# CLAUDE.md

A public test target for Kentik synthetic tests, for Brian's Kentik training course (`briandav22/kentik-training`; decisions and backlog in `briandav22/kentik-training-docs`). One VM serves a made-up courier's web page, answers ping, and answers DNS for one name, and all three get slow (DNS turns wrong for the second half) for ten minutes from :05 and :35 past every hour (UTC). `README.md` covers setup, the tests to make in Kentik, and how it works.

## Rules

- Python 3 standard library only, plus Caddy for HTTPS. Ubuntu 24.04 is the target VM; `setup.sh` must stay safe to run again (it updates and keeps `/etc/synth-site.conf`).
- Slow only what a test should see: ping replies (IPv4 ICMP out), `/` and the tracking map, and DNS for its one name. The DNS server answers for no other name, so it can never act as a resolver. SSH, `/health` and the other files stay fast. The shaper removes only a qdisc that looks like its own.
- The page loads nothing from the internet, so a page load test measures this server alone, and every answer is `Cache-Control: no-store`.
- The page is a made-up company: no real company, customer or person.
- Students may watch the page, so it never says it is slow on purpose; `/status` is for the instructor.
- Kentik claims (test types, what results show) end with "Kentik SE team: confirm" until confirmed.
- Never commit credentials or a VM's SSH keys.

## Check a change

`python3 -m unittest discover -s tests -t .`. The ping slowing needs root and the `sch_prio` and `sch_netem` kernel modules: check it on the VM with `ping` and `sudo synthctl slow on`.

## Git

Work on a `claude/…` branch and open a pull request; Brian merges. `main` is what `setup.sh` installs.
