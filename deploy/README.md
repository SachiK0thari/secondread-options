# Deploying the public demo

One AWS Lightsail instance runs the compose stack behind Caddy. Every push to `main` that passes
CI is deployed by [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml).

```
push to main ──► CI (lint, tests, evals) ──pass──► Deploy workflow ──ssh──► deploy/deploy.sh <sha>
                                                                            │ checkout <sha>
                                                                            │ compose up --build
                                                                            │ wait for the UI healthcheck
                                                                            └ roll back if unhealthy
```

What the public server runs ([`docker-compose.prod.yml`](../docker-compose.prod.yml)):

- **Caddy** is the only service that listens on the internet (80 and 443). It gets the TLS
  certificate and proxies to the UI.
- **The UI** runs as a hosted demo (`OPTIONS_SCOUT_HOSTED_DEMO=1`):
  - synthetic market data only;
  - a live model (DeepSeek V4.1 Flash through OpenRouter);
  - model spend capped at $0.50 per browser session and $1.00 per UTC day, after which the
    rule-based writer answers.
- **No market-data key reaches any container.**
- **The API is not started.**
- **The scheduler** refreshes the boards from the synthetic corpus and never calls the model.

Cost: about $12 a month for the 2 GB Lightsail plan. Model spend has a hard limit set on the
OpenRouter key itself.

## Setup, once (about 1 hour)

### 1. On your machine: the CI key

```bash
ssh-keygen -t ed25519 -N "" -C secondread-ci -f ~/.ssh/secondread_ci
cat ~/.ssh/secondread_ci.pub        # you paste this into step 3
```

### 2. Lightsail (region us-east-2)

1. Create an instance:
   - Linux/Unix, *OS Only*, **Ubuntu 24.04 LTS**, the **2 GB** plan;
   - keep the default SSH key pair (you log in with it as `ubuntu`).
2. Networking:
   - create a **static IP** and attach it;
   - IPv4 and IPv6 firewall: allow **SSH 22, HTTP 80, HTTPS 443**, and nothing else.
3. Why SSH 22 is open to every address: GitHub's runners have no fixed address. Logins are
   key-only (the bootstrap turns off passwords and root login), and the CI key can run only the
   deploy script.
4. Turn on **automatic snapshots**.

### 3. On the server

Log in with the browser SSH button, or with `ssh ubuntu@<static-ip>`, then:

```bash
curl -fsSLO https://raw.githubusercontent.com/SachiK0thari/secondread-options/main/deploy/bootstrap.sh
sudo bash bootstrap.sh <static-ip> '<the ssh-ed25519 line from step 1>'
```

The script prints the next commands and the values for GitHub. Then:

1. Add the deployment's OpenRouter key: `sudo -u deploy nano /home/deploy/secondread-options/.env`.
   - Create a **new key** for the deployment only, with a **credit limit of $10**.
   - Type it into the editor, never on a command line.
2. Run the first deploy with the command the script printed. The first build takes about
   5–10 minutes.
3. Open the printed `https://<ip-with-dashes>.sslip.io` address.

To use a domain you own instead:

1. Point an `A` record at the static IP.
2. Pass the domain as the third argument to `bootstrap.sh`, or set `SITE_ADDRESS` in `.env`.

### 4. GitHub: secrets and the site variable

```bash
gh secret set DEPLOY_SSH_KEY < ~/.ssh/secondread_ci
gh secret set DEPLOY_HOST --body '<static-ip>'
gh secret set DEPLOY_KNOWN_HOSTS --body '<the DEPLOY_KNOWN_HOSTS line the script printed>'
gh variable set SITE_URL --body 'https://<site>'
```

`DEPLOY_KNOWN_HOSTS` is read from the server's own host key file, so the workflow checks that it
is talking to your server (`StrictHostKeyChecking=yes`).

From now on every push to `main` that passes CI deploys itself, about 15 minutes after the push.
The run and the site link show under the repository's **Deployments**.

## Smoke test

| Check | Expected |
|---|---|
| `https://<site>` | The app loads; the banner says *Simulated data, not real quotes* |
| Setup → Data source | Synthetic data only; no key field |
| Check a trade | Paste a trade; the answer carries a Compliance badge |
| `nc -zv <static-ip> 8501` and `nc -zv <static-ip> 8000` | Both refused |
| `sudo -u deploy docker compose -f docker-compose.yml -f docker-compose.prod.yml ps` (in the app folder) | caddy, ui and scheduler running; ui healthy |

## Operating it

- **Deploy by hand:** `sudo -u deploy /home/deploy/secondread-options/deploy/deploy.sh <sha>`.
  The sha must already be on `origin/main`.
- **Roll back:** run the same command with an older sha. When the workflow sends an older sha
  (its CI finished after a newer one's), the script keeps the newer one instead.
- **Logs:** `docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail 100 ui`.
- **Model spend today:** see the snippet below.
- **Stop everything:** `docker compose -f docker-compose.yml -f docker-compose.prod.yml down`.
  The data volume stays.

Run this in the app folder to see today's model spend:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec ui python -c "import sqlite3; print(sqlite3.connect('data/spend.sqlite').execute(\"select day, round(usd, 4) from spend where scope='*' order by day desc limit 7\").fetchall())"
```
