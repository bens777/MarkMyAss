# Deploying MarkMyAss to markmyass.com

This is a step-by-step guide for deploying MarkMyAss (engine name:
GhostMark) on your own VPS, written for someone who isn't a
developer. It assumes your VPS already runs Caddy (if it runs something
else, the general shape is the same but the exact reload command will
differ).

MarkMyAss lives on its own apex domain, `https://markmyass.com` -- that
is the one and only canonical host. `www.markmyass.com` is NOT a second
site: Caddy permanently redirects it to the apex (see
`deploy/Caddyfile.snippet`), and no canonical URL, sitemap entry or
robots/llms line ever uses `www`. Point DNS `A`/`AAAA` records for BOTH
`markmyass.com` and `www.markmyass.com` at this VPS before starting --
Caddy's automatic HTTPS needs that to issue certificates for both
names.

## What you're deploying

- A small Docker container running MarkMyAss's web app on
  `127.0.0.1:8765` -- **not** exposed to the internet directly.
- The image is **built by GitHub Actions and pulled from GHCR**
  (`ghcr.io/bens777/markmyass:latest`) -- the VPS never compiles
  anything itself. Every push to `main` publishes a fresh image.
- ExifTool and c2patool (for independent verification) installed inside
  that same image, automatically, when GitHub Actions builds it.
- Caddy serves `https://markmyass.com` as its own site and
  proxies every request to that container. MarkMyAss itself never
  touches the public internet directly.
- (If you'd rather keep MarkMyAss at a subpath of an existing domain
  instead of its own domain -- e.g. `https://example.com/ghostmark` -- both
  `docker-compose.prod.yml` and `deploy/Caddyfile.snippet` document that
  as "Option B." Everything else in this guide is the same either way.)

## One-time setup

**1. SSH into your VPS** the way you normally do.

**2. Make sure Docker and Docker Compose are installed.**

```bash
docker --version
docker compose version
```

If either command says "not found," install Docker first (see
https://docs.docker.com/engine/install/ for your VPS's Linux
distribution), then come back here.

**3. One-time: make sure the GHCR package is public.**

The very first time GitHub Actions publishes the image, GitHub creates
the `markmyass` package as **private** (that's GitHub's default, even
for public repositories). Make it public once so the VPS can pull it
anonymously, with no `docker login` and no token stored on the VPS:

1. On GitHub, open your profile → **Packages** → **markmyass**
   (direct link: https://github.com/users/bens777/packages/container/package/markmyass).
2. On the package page, click **Package settings** (right-hand side).
3. At the bottom, under **Danger Zone**, click **Change visibility**,
   select **Public**, and confirm by typing the package name.

This only ever needs to be done once (note: GitHub does not let you make
a public package private again).

**4. Get the MarkMyAss deploy files onto the VPS.**

If you don't already have them there:

```bash
cd /opt
git clone https://github.com/bens777/MarkMyAss.git
cd MarkMyAss
```

If you already cloned it before, just update it:

```bash
cd /opt/MarkMyAss
git pull
```

(The clone is only needed for `docker-compose.prod.yml` and the Caddy
snippet -- the application code itself arrives inside the pulled image.)

**5. Pull and start MarkMyAss.**

> **First installation only.** If a site is already running, and above all
> if it sells the paid lot, follow "Updating MarkMyAss later" instead: the
> command below uses `docker-compose.prod.yml` alone, which does not pass
> any Stripe variable to the container.

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
```

This downloads the ready-made image from GHCR (ExifTool and c2patool are
already inside it) and starts it in the background. Nothing is compiled
on the VPS. If you ever need to build locally instead (for development),
use `docker-compose.yml`, which keeps the `build: .` behavior.

**6. Confirm it's running correctly, from the VPS itself:**

```bash
curl -s http://127.0.0.1:8765/health
docker ps --filter name=markmyass
docker system df
df -h /
```

You should see something like:

```json
{"status": "ok", "ghostmark": "0.5.0", "exiftool_available": true, "c2patool_available": true}
```

If `exiftool_available` or `c2patool_available` is `false`, something is
wrong with the published image -- check the "Publish Docker image" run on
the repo's GitHub Actions page, then re-run step 5. MarkMyAss still runs fine with either one missing (it degrades to
"unknown"/"unverified" for the checks that tool would have performed), so
this isn't fatal, but you won't get independent verification for that
signal.

**7. Add MarkMyAss to your Caddy configuration.**

Open your existing Caddyfile (commonly `/etc/caddy/Caddyfile`):

```bash
sudo nano /etc/caddy/Caddyfile
```

Copy BOTH blocks from this repo's `deploy/Caddyfile.snippet` file --
the `www.markmyass.com { ... }` permanent redirect and the
`markmyass.com { ... }` site block -- and paste them as new, separate
site blocks anywhere in the file. They do not need to live inside any
other site's block, since markmyass.com is its own domain.

Save and exit (in `nano`: Ctrl+O, Enter, then Ctrl+X).

**8. Reload Caddy so it picks up the change:**

```bash
sudo systemctl reload caddy
```

(If your setup doesn't use systemd, use whatever command you normally
use to reload Caddy without dropping connections -- `caddy reload` if
you run it directly.)

**9. Visit it in a browser:**

```
https://markmyass.com
```

You should see the MarkMyAss page. Try pasting some text or uploading a
small PDF/image and running through Inspect → Clean → Verify → Download
to confirm everything works end to end.

## If you sell the paid lot: use an override file

`docker-compose.prod.yml` deliberately contains no payment setting. A
variable that is only in `.env` does **not** reach the container unless a
compose file forwards it, so starting the site with
`docker-compose.prod.yml` alone **turns payments off** without any error.

Keep a second compose file on the server, outside this repository and
readable by administrators only. It forwards the variables by name; the
values stay in `.env`, which must never be committed:

```yaml
services:
  ghostmark:
    environment:
      GHOSTMARK_BATCH_ENABLED: "true"
      GHOSTMARK_STRIPE_SECRET_KEY: "${GHOSTMARK_STRIPE_SECRET_KEY:?missing}"
      GHOSTMARK_STRIPE_PRICE_ID: "${GHOSTMARK_STRIPE_PRICE_ID:?missing}"
      GHOSTMARK_COMMERCE_DB: "/data/commerce.db"
      # Mandatory terms-of-sale box on Stripe Checkout. Set to "true" only
      # after adding https://<your-domain>/legal as the terms of service URL in
      # your Stripe account: without it Stripe refuses every new payment.
      GHOSTMARK_STRIPE_TERMS_CONSENT: "false"
      GHOSTMARK_BATCH_PRICE_CENTS: "199"
      GHOSTMARK_BATCH_MAX_FILES: "5"
      # Set this explicitly: otherwise the GHOSTMARK_LOT_DAYS default in
      # docker-compose.prod.yml applies (7 days, capped at 72 hours).
      GHOSTMARK_LOT_HOURS: "24"
```

`:?missing` makes Compose refuse to start if a value is absent, instead of
silently disabling payments. `GHOSTMARK_COMMERCE_DB` must be on the `/data`
volume, or payment records are lost when the container is recreated.

## Updating MarkMyAss later

Always use the **same compose files** as the running site. To see which ones
and which image it uses (this prints no secret):

```bash
docker inspect -f '{{.Config.Image}} {{index .Config.Labels "com.docker.compose.project.config_files"}}' "$(docker ps -q --filter publish=8765)"
```

Do not share the output of `docker compose config` or of a full
`docker inspect`: both print secret values.

**1. Define the command once**, for the current terminal session:

```bash
cd /opt/MarkMyAss
# Without the paid lot, remove the second -f.
dc() { docker compose -f docker-compose.prod.yml -f /path/to/your-override.yml "$@"; }
curl -s http://127.0.0.1:8765/api/config   # note "batch_enabled"
```

**2. Back up the payment database** (skip without the paid lot). This is
safe while the site is running:

```bash
( umask 077; dc exec -T ghostmark python -c '
import os, sqlite3, sys
src = sqlite3.connect("file:" + os.environ["GHOSTMARK_COMMERCE_DB"] + "?mode=ro", uri=True)
dst = sqlite3.connect("/tmp/commerce-backup.db")
src.backup(dst)
dst.close()
sys.stdout.buffer.write(open("/tmp/commerce-backup.db", "rb").read())
os.remove("/tmp/commerce-backup.db")
' > ~/commerce-backup-$(date +%F-%H%M).db ) && ls -l ~/commerce-backup-*.db
```

Stop here if the command fails or the new file is empty.

**3. Keep the current version for a rollback:**

```bash
docker tag "$(docker inspect -f '{{.Image}}' "$(dc ps -q ghostmark)")" markmyass:rollback
git rev-parse HEAD   # note this commit
```

**4. Get the new version.** Update the files, then the image:

```bash
git pull --ff-only
dc pull ghostmark
```

If your override sets a locally built `image:`, `pull` does not update it.
Rebuild it under that same name instead:
`docker build -t <image-name-from-your-override> .`

**5. Start it, then check that payments are still on:**

```bash
dc up -d
sleep 15
curl -s http://127.0.0.1:8765/health
curl -s http://127.0.0.1:8765/api/config
```

If the site sells the paid lot, `batch_enabled` must be `true`. If it is
not, roll back immediately.

No Caddy changes are needed for a routine update (only if this guide's
deploy files change, which will be called out in the project's
CHANGELOG.md).

### Rolling back

```bash
printf 'services:\n  ghostmark:\n    image: markmyass:rollback\n    pull_policy: never\n' > ~/markmyass-rollback.yml
dc -f ~/markmyass-rollback.yml up -d
curl -s http://127.0.0.1:8765/api/config
```

This restores the previous image and keeps the payment database as it is.
Do not restore the database backup unless the database itself is damaged:
it would erase the payments made since. If the compose files changed too,
first run `git checkout <commit noted in step 3>`.

## Checking logs / troubleshooting

These commands use the `dc` shortcut defined in "Updating MarkMyAss later".

```bash
dc logs -f
```

Press Ctrl+C to stop watching.

To check the container is healthy:

```bash
dc ps
```

To restart it:

```bash
dc restart
```

## What's different from running MarkMyAss locally

The local desktop version of MarkMyAss (`ghostmark ui` on your own
computer) keeps files 100% on your machine. This hosted version at
markmyass.com is different: uploaded files are processed
temporarily on the VPS and automatically deleted within a few minutes
(a session's cleaned file and its Verification Receipt aren't
necessarily downloaded at the same moment, so deletion is on a timer
rather than tied to the first download -- see `PRIVACY.md` for the exact
policy). Nothing is stored permanently, logged, or put in a database,
but it isn't the same "never leaves your device" guarantee as the local
tool.

## Configuration reference

The variables below are set in `docker-compose.prod.yml` already, with
reasonable defaults. You only need to touch them if you want to change
behavior:

| Variable | Default | What it does |
| --- | --- | --- |
| `GHOSTMARK_MAX_UPLOAD_MB` | `10` | Max upload size for binary formats (images/PDF). Text files (TXT/MD/JSON/CSV) are additionally capped at 2 MB in code -- large-text cleaning is CPU-bound and can outlive the processing timeout |
| `GHOSTMARK_SESSION_TTL_MINUTES` | `8` | How long an unclaimed cleaned file is kept before automatic deletion (max 15) |
| `GHOSTMARK_RATE_LIMIT_PER_MINUTE` | `20` | Requests per minute allowed per visitor IP on the API |
| `GHOSTMARK_MAX_CONCURRENT` | `4` | Max file-processing jobs running at once |
| `GHOSTMARK_PROCESSING_TIMEOUT_SECONDS` | `30` | Hard timeout per processing job |

One small note about the homepage's live activity counter: it counts
active visitors in the memory of the single Uvicorn worker this
deployment runs, which is exact for this architecture. A container
restart resets it to zero (it repopulates within minutes as visitors'
heartbeats arrive) -- that's acceptable for a decorative counter. If
MarkMyAss ever scales to multiple workers or replicas, the presence
layer would need shared state (e.g. Redis); deliberately not added
today.
