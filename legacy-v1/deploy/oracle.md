# Deploying SnapMatch on an Oracle Cloud Always Free VM

Zero cost: this uses only the Always Free tier, DuckDNS (free), and Let's Encrypt
(free, via Caddy). **[Assumption: Oracle's Always Free terms have not changed since
late 2026 — re-check the Always Free page before signing up, since Oracle asks for a
card at signup for identity checks but should not charge it for Always Free resources.]**

## 1. Create the VM

1. Sign up at [cloud.oracle.com](https://cloud.oracle.com) (free tier).
2. Create a compute instance:
   - Shape: **VM.Standard.A1.Flex** (Arm, Always Free eligible) — 1–4 OCPUs, 6–24 GB RAM all free.
     A1 capacity is sometimes unavailable in a region; retry later or try a different availability domain.
   - Image: **Ubuntu 22.04** (or the latest LTS Oracle offers for Arm).
   - Add your SSH public key during creation.
3. Note the instance's public IP.

## 2. Open the firewall (two layers — both are required)

**a) OCI Security List** (cloud-side firewall, blocks traffic before it reaches the VM):
In the console, open your VCN → the subnet's security list → add ingress rules:
- TCP port 80, source `0.0.0.0/0`
- TCP port 443, source `0.0.0.0/0`

**b) iptables on the VM itself** (Oracle's Ubuntu images also firewall at the OS level):
```sh
sudo iptables -I INPUT -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save   # or: sudo iptables-save | sudo tee /etc/iptables/rules.v4
```
Do **not** open port 8000 publicly — only Caddy (on 80/443) should be reachable; uvicorn
binds to 127.0.0.1 only (see the systemd unit below).

## 3. Install packages

```sh
sudo apt update
sudo apt install -y python3.11 python3.11-venv git curl debian-keyring debian-archive-keyring apt-transport-https
```

Install Caddy (official repo, free, automatic HTTPS):
```sh
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

## 4. Create the app user and pull the code

```sh
sudo useradd -r -m -d /opt/snapmatch -s /usr/sbin/nologin snapmatch
sudo -u snapmatch git clone <your private repo url> /opt/snapmatch
cd /opt/snapmatch
sudo -u snapmatch python3.11 -m venv .venv
sudo -u snapmatch .venv/bin/pip install -r requirements.txt
sudo -u snapmatch .venv/bin/python scripts/fetch_models.py
```

If the repo is private, set up a deploy key or a personal access token for the clone;
do not commit `.env` or anything under `data/` (already in `.gitignore`).

## 5. Configure

```sh
sudo -u snapmatch cp .env.example .env
sudo -u snapmatch nano .env
```
Fill in at least: `SNAP_BASE_URL=https://yoursubdomain.duckdns.org`, `SNAP_SECRET_KEY`
(a long random string), `SNAP_ALLOW_SIGNUP=0` once your one account exists, and the
Gmail SMTP settings (see BUILD_PLAN task 4).

**Note for systemd**: `EnvironmentFile=` (used below) does not strip trailing
`# comment` text the way the app's own loader does — if you keep `.env.example`'s
inline comments, remove them from `.env` before relying on systemd to read the file,
or just run `sudo -u snapmatch .venv/bin/uvicorn app.main:app` once by hand first to
confirm settings load (the app's own loader does strip them).

## 6. systemd service

Copy [`snapmatch.service`](snapmatch.service) in:
```sh
sudo cp deploy/snapmatch.service /etc/systemd/system/snapmatch.service
sudo systemctl daemon-reload
sudo systemctl enable --now snapmatch
sudo systemctl status snapmatch
```
It runs **one** uvicorn worker, since the matching worker thread lives inside that one
process — running more than one process would start the worker more than once and
double-process every photo. It also passes `--proxy-headers`, so `request.client.host`
inside the app is the real guest IP (from the `X-Forwarded-For` header Caddy adds) and
not Caddy's own loopback address — without this, every guest would look like the same
IP to the app, and the per-IP rate limit on guest signups (`SNAP_GUEST_RATE_LIMIT`)
would silently become one shared limit for the whole event instead of one per guest.

## 7. DuckDNS (stable subdomain) + Caddy (HTTPS)

1. Create a free subdomain at [duckdns.org](https://www.duckdns.org), e.g. `yourwedding.duckdns.org`,
   pointed at the VM's public IP. Note your DuckDNS token.
2. Keep it current with [`duckdns-update.sh`](duckdns-update.sh) on a cron job:
   ```sh
   sudo -u snapmatch crontab -e
   # add:
   */5 * * * * /opt/snapmatch/deploy/duckdns-update.sh yourwedding YOUR_TOKEN >> /opt/snapmatch/data/duckdns.log 2>&1
   ```
3. Edit [`Caddyfile`](Caddyfile) with your real subdomain and email, then:
   ```sh
   sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
   sudo systemctl reload caddy
   ```
   Caddy gets a Let's Encrypt certificate automatically on first request and renews
   it by itself. The Caddyfile also raises the upload body limit to 50 MB (the app's
   own per-file limit is 40 MB, so this leaves headroom).

Visit `https://yourwedding.duckdns.org/healthz` — it should return `{"ok": true}` over HTTPS.

## 8. Nightly backup

[`backup.sh`](backup.sh) tars `data/` (the SQLite DB and every photo) to a dated file
and keeps the last 14. Add it to the `snapmatch` user's crontab:
```sh
sudo -u snapmatch crontab -e
# add:
0 3 * * * /opt/snapmatch/deploy/backup.sh /opt/snapmatch /opt/snapmatch/backups >> /opt/snapmatch/backups/backup.log 2>&1
```
Copy the `backups/` folder off the VM regularly too (e.g. `scp` to your laptop, or
Google Drive) — a backup that only lives on the same VM does not protect against
losing the VM.

## 9. Updating the app

```sh
cd /opt/snapmatch
sudo -u snapmatch git pull
sudo -u snapmatch .venv/bin/pip install -r requirements.txt
sudo systemctl restart snapmatch
```
Photos already on disk and the database are untouched by a restart; only the
in-memory worker and any photos mid-upload are interrupted (uploads should be retried
by the browser's own retry/progress logic in `upload.js`).

## Troubleshooting

- `sudo systemctl status snapmatch` / `sudo journalctl -u snapmatch -f` for app errors.
- `sudo systemctl status caddy` / `sudo journalctl -u caddy -f` for HTTPS/proxy errors.
- If HTTPS fails to issue, double check DNS (`dig yourwedding.duckdns.org`) matches the
  VM's IP, and that ports 80/443 are open in **both** the OCI security list and iptables.
