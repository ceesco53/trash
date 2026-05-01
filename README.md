# Craven County Solid Waste Notifier

A web app that shows trash and recycling pickup dates for a Craven County, NC address, with opt-in SMS reminders via Twilio.

## What it does

- Scrapes the Craven County ArcGIS solid waste map to find:
  - Next **trash pickup** date (weekly)
  - Next **recycling pickup** date (biweekly, from county data)
  - Nearest **convenience center** with hours and phone
- Serves a clean web UI at port 8080
- Sends scheduled SMS reminders to subscribers:
  - **Monday at 10 AM EST** — recycling pickup alert
  - **Wednesday at 2 PM EST** — trash day reminder
- Each message includes a one-click unsubscribe link

---

## Project structure

```
.env.example     — Sample environment file (copy to .env and fill in)
scrape.py        — ArcGIS data fetcher (address → pickup dates + nearest site)
web.py           — HTTP server (UI, /subscribe, /unsubscribe), scheduler
notify.py        — SMS (Twilio) dispatch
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
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` — required for SMS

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

Add these to your `.env`:

```
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your_auth_token_here
TWILIO_FROM_NUMBER=+19105551234
```

Then restart `python web.py`.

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

The `deploy.sh` script builds the image, pushes it to GitHub Container Registry (`ghcr.io/ceesco53/trash`), and applies all manifests. It also creates or updates the `trash-notify` Kubernetes secret from your `.env` values automatically.

### Prerequisites

- `docker` and `kubectl` in your PATH
- `kubectl` configured for your cluster
- Logged in to GHCR: `docker login ghcr.io -u ceesco53`

### Step 1 — Fill in `.env`

```bash
cp .env.example .env
# edit .env — set CRAVEN_ADDRESS, INGRESS, and TWILIO_* values
```

### Step 2 — Deploy

```bash
./deploy.sh          # builds :latest, pushes, applies all manifests
./deploy.sh v1.2.3   # builds and pins a specific tag
```

The script applies manifests in dependency order (namespace → secret → PVC → deployment → service → ingress) and waits for the rollout to finish.

### Step 3 — Verify

```bash
kubectl -n trash get pods
kubectl -n trash logs -l app=trash
curl https://trash.your-domain.com/health
```

### Updating credentials later

Re-run `./deploy.sh` — it upserts the secret from your current `.env` on every deploy. No manual `kubectl` commands needed.

---

## Environment variable reference

| Variable | Default | Description |
|---|---|---|
| `CRAVEN_ADDRESS` | _(required)_ | Address to look up in the Craven County GIS, e.g. `123 Main St` |
| `INGRESS` | _(required for deploy)_ | Public hostname used by `deploy.sh` for the k8s ingress and `BASE_URL` |
| `SUBSCRIBERS_DB` | `subscribers.db` | Path to the SQLite database file |
| `BASE_URL` | `http://localhost:8080` | Public URL — used in unsubscribe links (set automatically from `INGRESS` in k8s) |
| `TWILIO_ACCOUNT_SID` | _(required)_ | Twilio Account SID |
| `TWILIO_AUTH_TOKEN` | _(required)_ | Twilio Auth Token |
| `TWILIO_FROM_NUMBER` | _(required)_ | Your Twilio phone number (E.164) |

---

## Notification schedule

| Day | Time (EST) | What is sent |
|---|---|---|
| Monday | 10:00 AM | Recycling pickup date reminder |
| Wednesday | 2:00 PM | Trash day reminder |

Reminders are sent to every active subscriber. Each message includes an unsubscribe link that immediately removes the subscriber from the database.

---

## Troubleshooting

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
- If `BASE_URL` defaults to `localhost`, links in messages will not resolve from outside the server
