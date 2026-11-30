# Deploying SnapMatch from a laptop + Cloudflare quick tunnel

Fallback to [oracle.md](oracle.md) if Oracle's Always Free ARM capacity is not
available in your region, or you would rather not run a VM. The laptop must stay on
and awake the whole time guests might view their photos (through the wedding, and
until you move to a real server or everyone has their photos).

## 1. Install cloudflared

Free, no Cloudflare account needed for a quick tunnel.
- **Mac**: `brew install cloudflared`
- **Windows**: download the installer from
  [Cloudflare's downloads page](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)

## 2. Create the GitHub Pages redirect repo (one time)

The tunnel's `https://<random-words>.trycloudflare.com` address changes every time
you start it, but your printed QR code and the links already in sent emails must
never change. A small GitHub Pages site that always forwards to wherever the tunnel
currently is solves that.

1. Create a new **public** GitHub repo, e.g. `yourname/snapmatch-link`.
2. Clone it locally, next to (not inside) your `snapmatch` folder:
   `git clone https://github.com/<you>/snapmatch-link ../snapmatch-link`
3. Copy [`gh-pages-redirect/index.html`](gh-pages-redirect/index.html) into it, commit, push.
4. In the repo's GitHub Settings → Pages, set the source to the `main` branch, root folder.
5. Note the Pages address, e.g. `https://yourname.github.io/snapmatch-link/`.

## 3. Configure SnapMatch to use that address

In `.env`:
```
SNAP_BASE_URL=https://yourname.github.io/snapmatch-link
SNAP_LINK_STYLE=redirect
```
With `SNAP_LINK_STYLE=redirect`, the QR code, poster, and emails all point at
`SNAP_BASE_URL/?e=<code>` or `/?g=<token>` instead of the usual `/e/<code>` path —
the redirect page forwards those on to wherever the tunnel currently is. The app's
own routes are unaffected either way.

## 4. Run it

```sh
python scripts/run_laptop_tunnel.py --gh-pages-repo ../snapmatch-link --port 8000
```
This starts uvicorn, starts the tunnel, reads the new trycloudflare.com URL from
cloudflared's own output, and pushes that URL into your redirect repo's `index.html`
automatically. Leave the terminal open; Ctrl+C stops both uvicorn and the tunnel.

If you restart (laptop reboot, tunnel drop), just run the command again — the URL
will be different, and the script pushes the new one, but your printed QR code and
every email already sent keep working because they only ever pointed at the fixed
GitHub Pages address.

## 5. Stop the laptop from sleeping

**Mac**: `caffeinate -dims &` before starting the tunnel (or System Settings → Battery
→ "Prevent automatic sleeping" while plugged in).

**Windows**: `powercfg /change standby-timeout-ac 0` (run once, as Administrator) to
stop the screen/sleep timeout while plugged in; undo later with
`powercfg /change standby-timeout-ac 30` (or whatever your previous value was).

## Done when

From your phone, on mobile data (not the venue WiFi, to prove it is really public),
the printed QR/link opens the guest page over HTTPS.
