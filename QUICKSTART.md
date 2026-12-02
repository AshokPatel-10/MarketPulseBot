# MarketPulseBot — 10-minute setup checklist

## 1. Create Telegram bot

- Open https://t.me/BotFather
- Send `/newbot` and save the bot token.
- Keep the token private.

## 2. Create free Upstox market-data token

- Open https://account.upstox.com/developer/apps
- Go to **Analytics** → **Generate Token**.
- Copy the read-only Analytics Token. It is documented as free and valid for one year.

## 3. Create a private GitHub repository

- Sign in to https://github.com/new
- Repository name: `MarketPulseBot`
- Choose **Private** and create it without a README/license/gitignore.

## 4. Upload the project from Termux (Android)

Save and extract this ZIP in your preferred project folder. Example using the user's Galaxy Experience folder:

```bash
termux-setup-storage
pkg update -y && pkg install -y git unzip python
mkdir -p "/storage/emulated/0/Galaxy Experience/MarketPulseBot"
cd "/storage/emulated/0/Galaxy Experience/MarketPulseBot"
```

If the ZIP is in that folder, extract it into the current directory (adjust the filename if needed):

```bash
unzip "/storage/emulated/0/Galaxy Experience/MarketPulseBot.zip"
```

Then connect the new empty GitHub repository and push:

```bash
git init
git add .
git commit -m "Initial MarketPulseBot deployment"
git branch -M main
git remote add origin https://github.com/AshokPatel-10/MarketPulseBot.git
git push -u origin main
```

When Git asks for a password, use a GitHub Personal Access Token with repository contents write access. Do not paste the token into chat or commit it to the project.

## 5. Deploy on Render Free

- Open https://dashboard.render.com/
- Connect GitHub if Render asks.
- **New** → **Blueprint** → select `AshokPatel-10/MarketPulseBot`.
- Review `render.yaml`; select the **Free** instance plan and Singapore region.
- Add these values when prompted or in the service Environment page:
  - `TELEGRAM_BOT_TOKEN` — BotFather token
  - `TELEGRAM_WEBHOOK_SECRET` — random 32+ character secret
  - `CRON_SECRET` — a different random 32+ character secret
  - `UPSTOX_ANALYTICS_TOKEN` — Upstox Analytics Token
  - `ALLOWED_USER_IDS` — leave blank for first deployment; fill after `/id`
- Deploy. Copy the resulting Render service URL.

Generate two secrets in Termux:

```bash
python -c 'import secrets; print("TELEGRAM_WEBHOOK_SECRET="+secrets.token_urlsafe(32)); print("CRON_SECRET="+secrets.token_urlsafe(32))'
```

## 6. Configure GitHub Actions secrets

In GitHub repo → **Settings** → **Secrets and variables** → **Actions**, add:

- `RENDER_BASE_URL` = the full Render URL (no trailing slash)
- `CRON_SECRET` = exactly the same value configured on Render
- `TELEGRAM_BOT_TOKEN` = the same BotFather token configured in Render
- `ALLOWED_USER_IDS` = your Telegram numeric user ID(s), comma-separated, same as Render

Ensure Actions are enabled. Then open **Settings → Actions → General → Workflow permissions** and select **Read and write permissions**. The news radar saves only hashed headline IDs and timestamps in `data/news_seen.json` in this private repository. It sends news directly to Telegram and does not depend on Render being awake.

The news radar checks every 15 minutes during Indian cash-market hours and every 30 minutes pre-market/after-hours on weekdays and hourly on weekends.

## 7. Allowlist your Telegram account

- Open your bot in Telegram and send `/id`.
- Copy the numeric user ID from its reply.
- In Render → service → **Environment**, set `ALLOWED_USER_IDS` to that number.
- Save/redeploy.
- Send `/start`, then `/status`, `/market`, `/scan`, `/news`, `/events`, `/watchlist` and test `/lotcost 12.50 75`.

## 8. Verify scheduled messages

In GitHub → **Actions**, manually run **MarketPulse Pre-Market** and **MarketPulse News Event Radar**. Confirm the bot receives the report / alert scan completes, then inspect each workflow's run history.

## Free-tier reality check

- Render Free sleeps after 15 minutes without inbound traffic; the first Telegram request after sleep can be slow.
- Render's free filesystem is ephemeral. The bot intentionally has no essential local database/state.
- GitHub Free includes 2,000 Actions minutes/month for private repositories. The radar runs about 1,184 times in a typical 30-day month, plus three weekday report workflows. Private job minutes are rounded up, so monitor actual billing/usage.
- Upstox Analytics Token is read-only and cannot place orders. It does not guarantee every instrument or data point will be available.
- RSS headlines are not a substitute for NSE/BSE filings. Verify corporate actions against the original exchange/company announcement.
- Free services and free APIs can change limits or terms. No service can promise 100% uptime or instant alerts at zero cost.
