# MarketPulseBot — Indian Market Telegram Research Desk

A personal, read-only Indian market research bot for NIFTY, BANKNIFTY, NSE F&O stocks and selected MCX futures (Gold, Silver, Crude Oil). It sends scheduled Telegram briefings and recent market-event headlines.

**Designed for a ₹5,000 account and options-buying research. It does not place orders. It does not guarantee a winning trade.**

## What it includes

- Telegram bot commands: `/market`, `/scan`, `/news`, `/status`, `/help`.
- 08:00 IST pre-market brief, 12:30 IST mid-session radar and 19:00 IST post-close / next-session scenarios, Monday–Friday.
- A free RSS-based market event radar every 15 minutes during the Indian market window. GitHub Actions scheduling can be delayed, so this is not a guaranteed instant alert feed.
- Read-only Upstox market quotes, F&O universe discovery, option-chain PCR / OI walls for NIFTY and BANKNIFTY, and selected MCX futures quotes.
- A deterministic, explainable rule set. No paid LLM API and no hidden AI data subscription.
- No database required. The bot's authorized user IDs and secrets live in environment variables.

## Free service architecture

| Component | Free service | Role |
|---|---|---|
| Bot/API | Render Free Web Service | HTTPS webhook receiver and report generator |
| Scheduler | GitHub Actions | Calls the Render job endpoint at scheduled times |
| Market data | Upstox Analytics Token | Free read-only market-data and option-chain APIs |
| News | Google News RSS | Public headline discovery and source links |
| Messaging | Telegram Bot API | Sends reports to your private Telegram chat |

There is no paid database, paid news provider, paid AI API, or market-data scraping from NSE pages.

### Important free-tier caveats

- Render Free Web Services spin down after 15 minutes without inbound traffic, and a cold start can take about a minute. The workflows first poll `/health`, then trigger the actual job. A Telegram command can also experience cold-start delay.
- Render's free web services have 750 instance-hours per workspace per month, ephemeral local filesystems, and no persistent disk. This app deliberately does not rely on local files for essential state. See [Render Free](https://render.com/docs/free).
- GitHub Free includes 2,000 Actions minutes/month for private repositories; standard Actions runners are free for public repositories. The 15-minute news scan should be well below the private-repo allocation in normal use, but check the account usage page. See [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
- GitHub scheduled workflows are best-effort, not tick-accurate. Public-repository scheduled workflows can be disabled after prolonged repository inactivity. Keep the repository active and monitor the Actions tab.
- Third-party free tiers and API terms can change. This is a free-tier hobby deployment, not a production-grade trading terminal.

## Market-data provider setup — Upstox (free)

The app expects an **Analytics Token**, not a trading token. Upstox documents it as free, read-only, valid for one year, and usable for Market Quote, Historical Data, Option Chain, Market Information, Fundamentals, News and WebSocket APIs without a static IP for these data endpoints. It cannot place or modify orders.

1. Create / sign in to an Upstox account.
2. Open [Upstox Developer Apps](https://account.upstox.com/developer/apps).
3. Open the **Analytics** tab and choose **Generate Token**.
4. Copy the full token once and store it securely. Do not paste it into source code or commit it to GitHub.
5. Add it to Render as `UPSTOX_ANALYTICS_TOKEN`.

References: [Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/), [Full Market Quotes](https://upstox.com/developer/api-documentation/get-full-market-quote/), [Option Chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/), [Instrument Master](https://upstox.com/developer/api-documentation/instruments/).

The option-chain endpoint currently does not support MCX. MCX futures prices are read through the market-quote API using the current instrument master. If the selected futures contract is not returned by your account/provider, the report will show no value rather than inventing one.

For a shorter phone-friendly checklist, see [QUICKSTART.md](QUICKSTART.md).

## Step 1 — Create the Telegram bot

1. Open Telegram and message [@BotFather](https://t.me/BotFather).
2. Run `/newbot`, choose a display name and username, and copy the bot token.
3. Do not post the token publicly. Anyone holding it can control your bot.
4. After deployment, open your bot chat and send `/id`. The bot replies with your numeric user ID even before allowlisting.

## Step 2 — Generate secrets

Generate two independent random strings. Run this locally in Python:

```bash
python -c "import secrets; print('TELEGRAM_WEBHOOK_SECRET=' + secrets.token_urlsafe(32)); print('CRON_SECRET=' + secrets.token_urlsafe(32))"
```

Keep both values private. `CRON_SECRET` must match in Render and GitHub Actions.

## Step 3 — Put the project on GitHub

1. Download and unzip this project.
2. Create a **private** GitHub repository, e.g. `MarketPulseBot`.
3. Upload the contents of this folder to the repository root. The `.github/workflows` folder must be included.
4. Ensure GitHub Actions are enabled for the repository.

A private repository keeps your source private. Do not add `.env`, tokens or secrets to the repository.

## Step 4 — Deploy the Render service

1. Sign in to [Render](https://dashboard.render.com/).
2. Choose **New → Blueprint** and connect the GitHub repository, or create a Web Service from that repository.
3. If creating a Web Service manually, use:
   - Runtime: **Python 3**
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Instance type: **Free**
   - Health check path: `/health`
4. Add the environment variables below in Render → Environment, then deploy.

| Variable | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token from BotFather |
| `TELEGRAM_WEBHOOK_SECRET` | Random secret generated in Step 2 |
| `CRON_SECRET` | Random secret generated in Step 2 |
| `UPSTOX_ANALYTICS_TOKEN` | Upstox Analytics Token (recommended) |
| `ALLOWED_USER_IDS` | Your numeric Telegram user ID, e.g. `123456789` |
| `MARKET_CAPITAL_INR` | `5000` |
| `MAX_RISK_PER_TRADE_INR` | `50` |

`RENDER_EXTERNAL_URL` is supplied automatically by Render. The app uses it to register the Telegram webhook on startup.

After deployment, open `https://YOUR-SERVICE.onrender.com/health`. It should return JSON with `"ok": true`.

## Step 5 — Connect GitHub Actions to Render

In GitHub repository → **Settings → Secrets and variables → Actions → New repository secret**, add:

| Secret | Value |
|---|---|
| `RENDER_BASE_URL` | Your Render URL, e.g. `https://marketpulse-telegram-bot.onrender.com` |
| `CRON_SECRET` | The exact same `CRON_SECRET` you set in Render |

The four workflows are already included:

- `pre-market.yml`: 08:00 IST weekdays
- `mid-session.yml`: 12:30 IST weekdays
- `post-close.yml`: 19:00 IST weekdays
- `news-radar.yml`: every 15 minutes from roughly 08:30 to 16:15 IST weekdays

GitHub cron uses UTC. The workflow comments show the India-time conversion. Scheduled starts can be delayed by GitHub; use the Actions tab to inspect runs. You can also run a workflow manually from **Actions → select workflow → Run workflow**.

## Step 6 — Test it

1. Send `/start` to the Telegram bot.
2. Send `/id` and copy your numeric Telegram user ID.
3. Set `ALLOWED_USER_IDS` in Render and redeploy.
4. Send `/status` and `/market`.
5. In GitHub Actions, manually run **MarketPulse Pre-Market** to test a scheduled push.

Expected behaviour:
- Without Upstox token: bot still sends news headlines and labels market data as not connected.
- With token: index, F&O equity and available commodity quotes become available; the option chain adds PCR and OI-wall context for NIFTY / BANKNIFTY.
- If a provider returns stale, missing or invalid data, the app reports it as unavailable instead of filling gaps with estimates.

## Commands

| Command | Function |
|---|---|
| `/market` | Index, options structure, F&O movers, MCX futures, news |
| `/scan` | F&O stock momentum scan |
| `/news` | Recent news feed |
| `/status` | Configuration status |
| `/help` | Commands and schedule |

## ₹5,000 capital and options risk

The bot does not automatically tell you to buy a CE or PE. It provides conditional scenarios and market structure. Before considering any contract, verify current expiry, lot size, bid/ask spread, liquidity, premium × lot size, and broker charges. A long option can lose the entire premium paid. If one lot's premium outlay or plausible loss exceeds your chosen risk limit, the correct output is **paper-trade only / no trade**.

The configured ₹50 per idea is a research guardrail, not an enforceable broker stop-loss. The bot cannot place, modify or close orders and does not monitor your positions.

## Data integrity and limitations

- No scraping of NSE/BSE pages or their private website endpoints. NSE's site terms prohibit systematic automated data collection. Use an authorized broker data API for personal market-data access.
- Google News RSS is a headline discovery layer, not an exchange filing feed. For corporate actions, verify the original NSE/BSE company announcement before acting.
- Free sources do not provide a guaranteed 24/7, low-latency corporate-action firehose. The news radar polls on a 15-minute cadence and may miss or delay items.
- The app currently does not have exchange holiday calendars, live VWAP, market breadth, participant-wise FII/FPI OI, or tick-by-tick price alerts. It will not pretend these metrics are available.
- No ML / LLM is used. The report logic is deterministic so data provenance and conditions remain inspectable.
- This is personal research software, not investment advice. It is not a SEBI-registered investment adviser or research analyst.

## Run locally

```bash
python -m venv .venv
# Windows PowerShell:
.venv\\Scripts\\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # then fill the variables; export/load them in your shell
uvicorn app.main:app --reload --port 8000
```

For local testing, set `BASE_URL` only if you have a public HTTPS tunnel; Telegram webhooks cannot call `localhost`.

## Tests

```bash
pip install pytest
pytest -q
```

## Troubleshooting

- **Telegram bot does not reply:** verify `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and Render's `RENDER_EXTERNAL_URL`; inspect Render logs. Re-deploy after changing environment variables.
- **Bot says private:** set the exact numeric ID returned by `/id` in `ALLOWED_USER_IDS`, then redeploy.
- **Market data not connected:** regenerate the Upstox Analytics Token if revoked/expired and update `UPSTOX_ANALYTICS_TOKEN`.
- **No scheduled messages:** check GitHub Actions are enabled; confirm the two repository secrets; open the workflow run logs. Confirm `CRON_SECRET` matches exactly on both platforms.
- **First request is slow:** this is expected on Render Free after idle spin-down.
- **Duplicate / missed news:** RSS publication dates and GitHub scheduled runs are best-effort. Duplicate suppression is in-memory and can reset after a Render restart.
