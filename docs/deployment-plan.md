# Deployment plan: AWS Lightsail (us-east-2), Google sign-in, encrypted per-user keys

Status: written 2026-12-09 against `main` at `8e0eeca`. Nothing here is built yet.
Decisions taken 2026-12-09: host on AWS in **us-east-2 (Ohio)**; one VM running the existing
`docker compose` stack behind Caddy; **Google sign-in** (Streamlit `st.login`, OpenID Connect);
each user's market-data key **saved encrypted**; users without a key get **synthetic demo data**.

Line numbers drift; each step names the function or file.

---

## Why the design looks like this

MarketData.app's terms forbid making its data "available to anyone" other than the licensee.
A hosted app that other people can open therefore must not:

1. answer them with the operator's `MARKETDATA_TOKEN` (or Alpha Vantage key);
2. show them live chains fetched with anyone else's key, cached or not (the bundled fixtures in
   `tests/fixtures/market/` are synthetic, from `scripts/make_synthetic_market.py`, and are safe
   to show with their *Simulated data, not real quotes* label);
3. show them numbers derived from the operator's feed, such as IV rank from
   `data/iv_snapshots.sqlite`, which the scheduler fills with the operator's token.

So every visitor signs in, each one brings their own key (stored encrypted, used only for their
runs), and everyone else sees clearly labelled synthetic chains. The market cache is already
scoped by a hash of the key (`data/market.py:credential_tag`, W41), so one user's quotes are
never served to another.

## What exists today (checked 2026-12-09)

| Piece | State | Where |
|---|---|---|
| Compose stack (api, ui, scheduler, shared `scout-data` volume) | done, healthchecks, non-root image | `docker-compose.yml`, `Dockerfile` |
| API auth | shared `X-API-Key`, per-thread `X-Thread-Token` (W37) | `api/main.py` |
| UI auth | **none**; compose binds it to `127.0.0.1:8501` | `docker-compose.yml` |
| UI key entry | per run, not stored; an empty field **falls back to the operator's `MARKETDATA_TOKEN`** | `ui/tabs/setup.py:_form`, `ui/session.py:market_for` |
| UI threads | random `ui<uuid>` ids in `st.session_state`; no owner, lost when the browser session ends | `ui/session.py:new_thread_id` |
| Fixture source | `paths.fixtures_dir: tests/fixtures` (real MarketData data) | `config/settings.yaml`, `data/fixtures.py` |
| Scheduler jobs | fixed tuple `snapshot_iv`, `refresh_trends`, `refresh_bottlenecks` | `jobs/scheduler.py:JOBS` |
| `cryptography`, `Authlib` | not runtime dependencies (`cryptography` arrives only via `mcp` → `pyjwt`) | `pyproject.toml` |

## Cost (AWS list prices as last known; confirm in the console)

| Item | Monthly |
|---|---|
| Lightsail instance, Linux, 2 GB RAM / 2 vCPU / 60 GB SSD, public IPv4 and 3 TB transfer included | ~$12 (4 GB plan ~$24 if memory is tight) |
| Lightsail static IP (free while attached) | $0 |
| Automatic snapshots (~$0.05 per GB-month of used disk) | ~$1–3 |
| Domain (Route 53 `.com` ~$15/year; Lightsail DNS zone free) | ~$1.25 |
| Google sign-in | $0 |
| **Total** | **~$15–17** (~$27–29 on the 4 GB plan) |

LLM calls (OpenRouter / DeepSeek, paid by the operator for every signed-in user) and any
MarketData plan are separate. Lightsail has offered the first months free on some plans; check
the plan page.

Lightsail over EC2: one fixed price that includes the IPv4 address (EC2 now bills public IPv4
by the hour), a simpler firewall and one-click snapshots. EC2 is worth it only if this later
needs autoscaling or managed databases.

---

## Order of work

| ID | Workstream | Main files | Effort | Depends on |
|---|---|---|---|---|
| D0 | Record the demo video and screenshots (PRD step 12.10) **first**, on the synthetic fixtures, locally | `scripts/demo_video/scenes.yaml` | M | none |
| D1 | Synthetic market fixtures as the public fallback | `scripts/`, `data/fixtures.py`, `config/settings.yaml`, `Dockerfile` | L (~1 day) | none |
| D2 | Google sign-in gate | `ui/streamlit_app.py`, `ui/auth.py` (new), `pyproject.toml` | S | none |
| D3 | Per-user data: threads owned by the signed-in user; delete my data | `ui/session.py`, `ui/userstore.py` (new) | S | D2 |
| D4 | Encrypted key store | `src/options_scout/security/keystore.py` (new), `ui/tabs/setup.py` | M | D2 |
| D5 | Close the operator-data paths for other users | `ui/session.py`, `jobs/scheduler.py`, compose | S | D1, D4 |
| D6 | LLM spend guard per user | `ui/session.py`, `config/settings.yaml` | S | D2 |
| D7 | PRIVACY.md, README "Deploy", PRD Phase 13 entry | docs | S | D2–D6 |
| D8 | AWS + Google Cloud setup and first deploy (console work, done by the operator) | `docker-compose.prod.yml`, `deploy/Caddyfile` (new) | 2–3 h | D1–D7 |

Rules from `PRD.md` section 1 apply: tests first, thresholds in `config/*.yaml`, `mypy --strict`
clean, no network in unit tests.

---

### D1. Synthetic market fixtures

**Steps.**
1. `scripts/make_synthetic_market.py`: for the ten `DEMO_TICKERS`, write `TickerFixture` JSON
   with `recorded_with="synthetic"`. Spot and a 90-day close path from a seeded GBM; chains priced
   with the repo's own BSM (`core/`) on a skewed vol surface; spreads widening away from the money;
   open interest and volume decaying with moneyness; plausible dividend yields and earnings dates;
   an `indices.json` with SPY, QQQ, VIX and T-bill values marked synthetic. Fixed seed, so the
   output is deterministic.
2. Output to `data/demo_market/` (committed). Add `paths.demo_market_dir` to `settings.yaml` and
   an `OPTIONS_SCOUT_FIXTURES_DIR` override so a deployment points fixture mode at it.
3. Label it everywhere it shows: the Setup radio says "Demo data (synthetic, not real prices)",
   the market overview strip says "synthetic", the report header says so.
4. The deployment image must not contain the real data: copy `data/demo_market/` and skip
   `tests/fixtures/market`, `tests/fixtures/llm` and `tests/fixtures/reports` (a `DEPLOY=1` build
   arg, or a separate `Dockerfile.prod`). Local tests, evals and goldens keep the real fixtures.
5. With live LLM mode in the deployment the LLM replay cache is not needed. If fixture LLM mode
   is used, the rule-based stand-ins answer (prompts change with the data, so the cache misses).

**Tests.** The generator is deterministic (same seed, same bytes); every synthetic chain passes
the same validators as recorded ones; the full screen runs end to end on `data/demo_market/` and
yields at least one CSP and one LEAPS candidate; a test fails if the built image contains
`tests/fixtures/market`.

**Acceptance.** `OPTIONS_SCOUT_FIXTURES_DIR=data/demo_market make demo` prints a report labelled
synthetic; `docker run --rm <image> ls tests/fixtures/market` fails.

### D2. Google sign-in gate

**Steps.**
1. Add `Authlib` (required by `st.login`) and `cryptography` as runtime dependencies in
   `pyproject.toml`; `make requirements`.
2. `ui/auth.py`: `require_login()` called at the top of `ui/streamlit_app.py`. When
   `st.user.is_logged_in` is false: show a short landing page (what the app is, the disclaimer,
   "Sign in with Google") and `st.stop()`. A "Sign out" button in the sidebar calls `st.logout()`.
3. Allowlist: `OPTIONS_SCOUT_ALLOWED_EMAILS` (comma list) and/or `OPTIONS_SCOUT_ALLOWED_DOMAINS`.
   Empty means open sign-up. Rejected users see "not on the access list" and a sign-out button.
   Also require `email_verified` to be true.
4. The user's identity is a hash of Google's stable `sub` claim (`sha256(sub + pepper)`, pepper
   from env), not the email. Emails can change and should not be the key of stored data.
5. Streamlit reads its auth settings from `.streamlit/secrets.toml`. The container writes that
   file at start from env (`OPTIONS_SCOUT_GOOGLE_CLIENT_ID`, `..._CLIENT_SECRET`,
   `..._COOKIE_SECRET`, `..._REDIRECT_URI`), `chmod 600`, never baked into the image:

   ```toml
   [auth]
   redirect_uri = "https://<domain>/oauth2callback"
   cookie_secret = "<64 random hex chars>"
   client_id = "<from Google Cloud>"
   client_secret = "<from Google Cloud>"
   server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
   ```

6. Local development without Google: `OPTIONS_SCOUT_AUTH=off` (refused when
   `OPTIONS_SCOUT_PUBLIC=1`), so `make ui` keeps working.

**Tests** (`AppTest`, `st.user` patched): signed out shows only the landing page and no tab
renders; an allowlisted user sees the tabs; a non-allowlisted or unverified user does not;
`OPTIONS_SCOUT_AUTH=off` with `OPTIONS_SCOUT_PUBLIC=1` refuses to start.

### D3. Per-user data

**Steps.**
1. `ui/userstore.py`, SQLite `data/users.sqlite`: `users(user_hash, created_at, last_seen)`,
   `threads(thread_id, user_hash, created_at, title)`. Every thread the UI creates is recorded
   with its owner; the UI only opens threads the signed-in user owns.
2. Optional, small: a "My conversations" list in the sidebar, so a user can return from another
   device.
3. "Delete my data": removes the user's saved keys (D4), their threads from the checkpoint
   database and their rows here. Also add a retention rule (accounts unused for N days are
   removed; N in config).

**Tests.** User A cannot open user B's thread id even when it is known; delete removes the
keys, the threads and the checkpoints.

### D4. Encrypted key store

**Design.**
- `src/options_scout/security/keystore.py`, SQLite `data/user_keys.sqlite` on the `scout-data`
  volume: `(user_hash, provider, key_version, nonce, ciphertext, last4, created_at, updated_at)`.
- AES-256-GCM (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`), random 96-bit nonce per
  write, associated data `user_hash|provider`, so a ciphertext copied to another user's row does
  not decrypt.
- Master key: `OPTIONS_SCOUT_KEY_ENCRYPTION_KEY` (32 random bytes, base64) from `.env`, never in
  the image or the repo. `key_version` allows rotation: a second env key decrypts old rows and a
  `rotate-keys` command re-encrypts them.
- The plaintext exists only inside the run that uses it: decrypt, build the `MarketData` facade,
  drop it. It is never put in `st.session_state`, logs, traces, reports or exceptions (extend the
  existing redaction tests).
- Without the master key the app still starts; saving a key is disabled with a clear message.

**UI** (`ui/tabs/setup.py`): "Your MarketData token: saved ••••1234 · Replace · Delete", same for
Tradier. Paste once, then each run uses the saved key. No key saved → the Demo data source.

**Open choice:** validate a key when it is saved. A real check is one quote request, about one
MarketData credit on the user's own account; the alternative is to accept it and report the
error on the first run.

**Tests.** Round trip; a wrong master key, a tampered ciphertext and a row moved to another user
all fail to decrypt; the stored file never contains the plaintext (grep the bytes); rotation
re-encrypts every row; the key does not appear in logs, traces or the report.

### D5. Close the operator-data paths for other users

**Steps.**
1. `ui/session.py:market_for`: the fallback to the operator's `MARKETDATA_TOKEN` applies only to
   users in `OPTIONS_SCOUT_ADMIN_EMAILS`. Everyone else uses their saved key or the demo data.
2. `jobs/scheduler.py`: read the job list from `OPTIONS_SCOUT_SCHEDULER_JOBS` (default unchanged).
   A public deployment runs without `snapshot_iv`, so no IV history from the operator's feed
   exists; IV rank falls back to the HV proxy, which is already labelled (W4). The operator can
   still run the IV job locally for their own use.
3. The API stays unpublished on the VM (Caddy routes only to the UI). It keeps its shared key for
   the operator's own use over an SSH tunnel. The MCP server stays local to Claude Desktop.
4. Check the bottleneck and trend boards' sources too: EDGAR and news headlines are public; FRED
   needs its attribution line and the pending cache and attribution fixes (see the API-key notes).

**Tests.** A non-admin user with no saved key never reaches a live `MarketData` (the facade is
the demo `FixtureSource`); `OPTIONS_SCOUT_SCHEDULER_JOBS` limits the pass.

### D6. LLM spend guard

The operator pays for every signed-in user's LLM calls. With open sign-up (decided 2026-12-09)
this workstream is a launch blocker.

**Steps.** Per-user caps in `config/settings.yaml` (e.g. screens per day, chat turns per hour) and
a global daily ceiling; counts kept in `data/users.sqlite`; past the cap the reply says so and the
deterministic stand-ins still answer. Set a hard monthly limit in the OpenRouter dashboard as
well.

**Tests.** The cap trips at the configured count and resets the next day; the global ceiling
trips for everyone.

### D7. Documentation

- `PRIVACY.md`: what Google sign-in shares (Google sees that a user signed in; the app stores the
  hashed `sub`, and the email if the allowlist needs it); keys are now stored, encrypted, and
  deletable; threads are tied to the account; retention and deletion. Replace "never written to
  disk" in `ui/tabs/setup.py` captions.
- `README.md` "Deploy": the Lightsail recipe below and the env variables.
- `PRD.md` section 14: a Phase 13 entry pointing here.

### D8. AWS and Google Cloud setup (operator, in the consoles)

**Account (once, free).** *Update 2026-12-09:* the AWS account is a course-cohort account the
operator signs in to as a federated user, with no access to billing, cost or account settings.
Steps 1 and 2 belong to the cohort's administrators; what matters is which services and regions
the account allows (Lightsail or EC2 in us-east-2), how long it lives, and whether a public site
may run on it. A domain bought outside AWS (step 6) keeps the address if the server moves.

1. Root user: enable MFA, then stop using it. Create an IAM user with admin rights and MFA for
   daily work.
2. Billing → Budgets: a monthly cost budget (e.g. $25) with email alerts at 80% and 100%.

**Lightsail, region us-east-2 (Ohio).**
3. Create instance: Linux/Unix, *OS Only*, Ubuntu 24.04 LTS, the 2 GB plan. Use your own SSH key
   (create it locally with `ssh-keygen -t ed25519`, upload the public half).
4. Networking: create a static IP and attach it. Firewall (IPv4 and IPv6): SSH 22 restricted to
   your own IP, HTTP 80 and HTTPS 443 open, nothing else.
5. Enable automatic snapshots.
6. Domain: register one (Route 53 or any registrar) and point an `A` record at the static IP.
   Google does not accept a bare IP address as a sign-in redirect, so a domain is required.

**Google Cloud (free).**
7. Create a project → OAuth consent screen: External, app name, support email, scopes `openid`,
   `email`, `profile` only. Keep it in **Testing** (your own email as test user) while building;
   once the deployment passes the smoke test, **Publish app** to "In production" so anyone with
   a Google account can sign in (open sign-up, decided 2026-12-09).
8. Clients → Create client → Web application → authorised redirect URIs
   `http://localhost:8501/oauth2callback` (local testing of D2) and, once the domain exists,
   `https://<domain>/oauth2callback`. Keep the client id and secret for `.env`.

**On the instance.**
9. `sudo apt update && sudo apt upgrade -y`; enable `unattended-upgrades`; install Docker Engine
   and the compose plugin from Docker's apt repository; add a 2 GB swap file (the image build and
   three Python containers are tight on 2 GB).
10. The repository is private: add a read-only deploy key on GitHub, clone.
11. Create `.env` (`chmod 600`) with: `OPTIONS_SCOUT_PUBLIC=1`, `OPTIONS_SCOUT_API_KEY`,
    `OPTIONS_SCOUT_LLM_MODE=live`, `OPENROUTER_API_KEY`, `OPTIONS_SCOUT_FIXTURES_DIR`, the four
    Google values, `OPTIONS_SCOUT_KEY_ENCRYPTION_KEY`, the user-hash pepper,
    `OPTIONS_SCOUT_ALLOWED_EMAILS`, `OPTIONS_SCOUT_ADMIN_EMAILS`, `OPTIONS_SCOUT_SCHEDULER_JOBS`.
    **Do not set `MARKETDATA_TOKEN`** on the server unless only admins can reach the fallback (D5).
    Store a copy of the encryption key and pepper in a password manager: losing them makes every
    saved key unreadable (users re-enter them); leaking them together with the volume exposes the
    keys (rotate).
12. `docker-compose.prod.yml` override: adds a `caddy` service (ports 80/443, volumes for its
    certificates) with `deploy/Caddyfile`:

    ```
    <domain> {
        encode gzip
        reverse_proxy ui:8501
    }
    ```

    and removes the published ports of `ui` and `api` (internal network only). Caddy gets the
    TLS certificate automatically and proxies Streamlit's websocket.
13. `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`.

**Smoke test.** `https://<domain>` shows the landing page; a test user signs in; a screen on demo
data is labelled synthetic; saving a key shows only the last four characters; a run with the
saved key uses live data; `docker compose ps` shows every service healthy; port 8501 and 8000
are closed from outside (`nc -zv <ip> 8501`).

**Updates.** `git pull && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
--build`. Snapshots cover the `scout-data` volume (user keys, threads, caches).

---

## Open decisions

1. ~~Allowlist or open sign-up at launch.~~ **Decided 2026-12-09: open sign-up** (the grader is
   not known in advance). Consequences: the Google app is published "In production" once the
   deployment works (D8 step 7), the allowlist variables stay empty, and the D6 spend caps are
   required before launch, not optional.
2. Validate a key on save (about one credit on the user's account) or on first run.
3. 2 GB or 4 GB Lightsail plan (start at 2 GB with swap; resize from a snapshot if needed).
4. Domain name.
