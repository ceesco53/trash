# Craven County Solid Waste Notifier

A web app that shows trash and recycling pickup dates for a Craven County, NC address, with opt-in email and SMS reminders.

## What it does

- Scrapes the Craven County ArcGIS solid waste map to find:
  - Next **trash pickup** date (weekly)
  - Next **recycling pickup** date (biweekly, from county data)
  - Nearest **convenience center** with hours and phone
- Serves a clean web UI at port 8080
- Sends scheduled reminders to subscribers:
  - **Monday at 10 AM EST** — recycling pickup alert
  - **Wednesday at 2 PM EST** — trash day reminder
- Subscribers can opt in by email, SMS (via Twilio), or both
- Each message includes a one-click unsubscribe link

---

## Project structure

```
.env.example     — Sample environment file (copy to .env and fill in)
scrape.py        — ArcGIS data fetcher (address → pickup dates + nearest site)
web.py           — HTTP server (UI, /subscribe, /unsubscribe), scheduler
notify.py        — Email (SMTP/Gmail) and SMS (Twilio) dispatch
subscribers.py   — SQLite subscriber store
requirements.txt — Python dependencies
Dockerfile       — Container image
deploy.sh        — Build, push, and deploy to Kubernetes
k8s/             — Kubernetes manifests
```

---

## Configuration

All configuration lives in a `.env` file in the project root. Copy the example and fill in your values:

```bash
cp .env.example .env
```

The `.env` file is git-ignored and never committed. See `.env.example` for all available variables. At minimum you must set:

- `CRAVEN_ADDRESS` — the street address to look up (e.g. `123 Main St`)
- `INGRESS` — your public hostname (e.g. `trash.your-domain.com`), used by `deploy.sh` to configure the k8s ingress and `BASE_URL`

---

## Running locally

### Prerequisites

- Python 3.11+
- A virtual environment (recommended)

```bash
cp .env.example .env   # then edit .env
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Start the web server

```bash
python web.py
```

The server starts on `http://localhost:8080`. It reads `.env` automatically on startup. Subscribers are stored in `subscribers.db` in the current directory.

### Test the scraper alone

```bash
python scrape.py
```

Prints trash/recycling dates and nearest convenience center to stdout.

---

## Setting up email notifications (Gmail)

Email uses Gmail's SMTP relay with an **App Password** (not your regular Gmail password).

### Step 1 — Enable 2-Step Verification on your Google account

Go to [myaccount.google.com/security](https://myaccount.google.com/security) and turn on 2-Step Verification if it isn't already on.

### Step 2 — Create a Gmail App Password

1. Go to [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
2. Select **Mail** as the app and **Other** as the device (name it "TrashBot" or similar)
3. Click **Generate** — copy the 16-character password shown (you won't see it again)

### Step 3 — Set the environment variables

```bash
export SMTP_USER="you@gmail.com"
export SMTP_PASS="xxxx xxxx xxxx xxxx"   # 16-char app password (spaces optional)
export SMTP_FROM="you@gmail.com"         # optional; defaults to SMTP_USER
export BASE_URL="http://localhost:8080"  # used for unsubscribe links
```

Then restart `python web.py`. When someone subscribes with an email address, reminders will be sent from your Gmail account.

To verify it works without waiting for a scheduled send, you can test it directly from Python:

```python
from notify import send_email
send_email("test@example.com", "Test", "Hello from TrashBot!")
```

---

## Setting up SMS notifications (Twilio)

SMS uses [Twilio](https://www.twilio.com). You need a Twilio account with a phone number.

### Step 1 — Create a Twilio account

Sign up at [twilio.com](https://www.twilio.com). The free trial gives you enough credit to test.

### Step 2 — Get your credentials

From the [Twilio Console](https://console.twilio.com):

- **Account SID** — shown on the dashboard (starts with `AC`)
- **Auth Token** — shown on the dashboard (click to reveal)
- **From Number** — your Twilio phone number in E.164 format (e.g., `+19105551234`)

  If you don't have a number, go to **Phone Numbers → Buy a Number** and get a US number with SMS capability.

### Step 3 — Set the environment variables

```bash
export TWILIO_ACCOUNT_SID="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
export TWILIO_AUTH_TOKEN="your_auth_token_here"
export TWILIO_FROM_NUMBER="+19105551234"
```

Then restart `python web.py`. When someone subscribes with a phone number, they'll receive SMS reminders.

> **Twilio free trial note:** The trial account can only send SMS to verified numbers. Go to **Verified Caller IDs** in the Twilio Console and add your own phone number to test.

To verify SMS works:

```python
from notify import send_sms
send_sms("+19105559999", "Test message from TrashBot!")
```

---

## Deploying with Docker

### Build and run locally with Docker

```bash
docker build -t trash .
docker run -p 8080:8080 --env-file .env \
  -e SUBSCRIBERS_DB="/data/subscribers.db" \
  -v "$(pwd)/data:/data" \
  trash
```

---

## Deploying to Kubernetes

The `deploy.sh` script builds the image, pushes it to GitHub Container Registry (`ghcr.io/ceesco53/trash`), and applies all manifests.

### Prerequisites

- `docker` and `kubectl` in your PATH
- `kubectl` configured for your cluster
- Logged in to GHCR: `docker login ghcr.io -u ceesco53`

### Step 1 — Fill in `.env`

```bash
cp .env.example .env
# edit .env — set CRAVEN_ADDRESS, INGRESS, SMTP_*, and TWILIO_* values
```

`deploy.sh` sources `.env` automatically and uses `envsubst` to inject `CRAVEN_ADDRESS` and `INGRESS` into the manifests before applying them.

### Step 2 — Create the Kubernetes secret for notifications

This secret holds SMTP and Twilio credentials. The deployment reads them via `secretKeyRef`.

```bash
kubectl -n trash create secret generic trash-notify \
  --from-literal=smtp_user="you@gmail.com" \
  --from-literal=smtp_pass="xxxx xxxx xxxx xxxx" \
  --from-literal=twilio_sid="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" \
  --from-literal=twilio_token="your_auth_token_here" \
  --from-literal=twilio_from="+19105551234"
```

If the `trash` namespace doesn't exist yet, `deploy.sh` will create it on the first run.

### Step 3 — Deploy

```bash
./deploy.sh          # builds :latest, pushes, applies all manifests
./deploy.sh v1.2.3   # builds and pins a specific tag
```

The script applies manifests in dependency order (namespace → PVC → deployment → service → ingress) and waits for the rollout to finish.

### Step 4 — Verify

```bash
kubectl -n trash get pods
kubectl -n trash logs -l app=trash
curl https://trash.your-domain.com/health
```

### Updating the secret later

```bash
kubectl -n trash delete secret trash-notify
kubectl -n trash create secret generic trash-notify \
  --from-literal=smtp_user="..." \
  --from-literal=smtp_pass="..." \
  --from-literal=twilio_sid="..." \
  --from-literal=twilio_token="..." \
  --from-literal=twilio_from="..."
kubectl -n trash rollout restart deployment/trash
```

---

## Environment variable reference

| Variable | Default | Description |
|---|---|---|
| `CRAVEN_ADDRESS` | _(required)_ | Address to look up in the Craven County GIS, e.g. `123 Main St` |
| `INGRESS` | _(required for deploy)_ | Public hostname used by `deploy.sh` for the k8s ingress and `BASE_URL` |
| `SUBSCRIBERS_DB` | `subscribers.db` | Path to the SQLite database file |
| `BASE_URL` | `http://localhost:8080` | Public URL — used in unsubscribe links (set automatically from `INGRESS` in k8s) |
| `SMTP_HOST` | `smtp.gmail.com` | SMTP server hostname |
| `SMTP_PORT` | `587` | SMTP server port (STARTTLS) |
| `SMTP_USER` | _(empty)_ | Gmail address — **required for email** |
| `SMTP_PASS` | _(empty)_ | Gmail App Password — **required for email** |
| `SMTP_FROM` | same as `SMTP_USER` | Sender address shown in emails |
| `TWILIO_ACCOUNT_SID` | _(empty)_ | Twilio Account SID — **required for SMS** |
| `TWILIO_AUTH_TOKEN` | _(empty)_ | Twilio Auth Token — **required for SMS** |
| `TWILIO_FROM_NUMBER` | _(empty)_ | Your Twilio phone number (E.164) — **required for SMS** |

If `SMTP_USER`/`SMTP_PASS` are not set, email sending is silently skipped. Same for Twilio — SMS is skipped if any of the three Twilio variables are missing.

---

## Notification schedule

| Day | Time (EST) | What is sent |
|---|---|---|
| Monday | 10:00 AM | Recycling pickup date reminder |
| Wednesday | 2:00 PM | Trash day reminder |

Reminders are sent to every active subscriber. Each message includes an unsubscribe link that immediately removes the subscriber from the database.

---

## Troubleshooting

**Email not sending**
- Check that `SMTP_USER` and `SMTP_PASS` are set in the environment where the server runs
- Confirm you're using a Gmail **App Password**, not your regular login password
- Make sure 2-Step Verification is enabled on the Google account
- Look for `[notify] SMTP not configured` in the server logs — that means the env vars are missing

**SMS not sending**
- Check that all three Twilio variables are set: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`
- On a Twilio trial account, the destination number must be verified in the Twilio Console
- Look for `[notify] Twilio not configured` in the logs — that means a variable is missing
- Make sure the `twilio` package is installed: `pip install twilio`

**Scrape fails / no data**
- The app calls the Craven County GIS server directly. If that server is down, data will not load
- Run `python scrape.py` manually to see the raw error
- The web UI shows an error card if the fetch fails; it retries on the next page load after the 6-hour cache expires

**Unsubscribe links don't work**
- Set `BASE_URL` to your actual public URL (e.g., `https://trash.your-domain.com`)
- If `BASE_URL` defaults to `localhost`, links in emails will not resolve from outside the server
