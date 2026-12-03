# MarketPulseBot v2 → v3 — upgrade an existing deployment

## v3 analytical upgrade

This adds `/forecast` and improves `/market` plus scheduled reports:

- Near-ATM CE/PE labels for long buildup, writing, short covering and long unwinding. A label requires premium change (full quote versus prior close) and OI change (option chain); missing inputs are unconfirmed.
- Five nearest-to-spot strikes are sampled for NIFTY and BANKNIFTY, with confirmed sample coverage shown.
- F&O-universe advance/decline breadth and five-level displayed bid/ask depth imbalance when supplied. Displayed depth is not executed order flow.
- Session-average/VWAP reference, classic pivot/R1/R2/S1/S2 levels and a five-input directional lean.
- Explicit disclosure when participant-wise FII/FPI derivatives and FII/DII cash flows are absent.

The score is a rule-based directional lean, not a statistical probability or guaranteed target. Pivot levels are mechanical references. No new API key, database, paid service or environment variable is required.

## v3 upgrade steps

1. Push this commit to `main`.
2. Let Render auto-deploy, or trigger a manual deploy.
3. Test `/forecast`, then `/market` and `/status` in Telegram.
4. Keep existing credentials; no new secrets are required.

---

Historical v2 migration notes follow.



This guide is for an already-running MarketPulseBot deployment. It does not require a new Render service or a new Telegram bot.

## What changes

- News alerts are sent directly from GitHub Actions to Telegram. The news workflow no longer wakes Render.
- High-impact events are classified: buybacks/open offers, bonus and split actions, rights issues/delisting, results, mergers/acquisitions, insolvency/default, major regulatory action, material orders and selected macro/commodity events.
- Routine market commentary and generic daily flow recaps are filtered out of push alerts.
- The radar runs every 15 minutes during the Indian cash-market window and every 30 minutes pre-market/after-hours on weekdays and hourly on weekends.
- Alert deduplication is persistent in `data/news_seen.json` in the private repository, so Render sleep/restarts no longer reset it.
- New Telegram commands: `/events`, `/watchlist`, and `/lotcost PREMIUM LOT_SIZE`.
- ATM option-chain snapshots now also show bid/ask spread, delta, IV, OI and volume when Upstox supplies those fields.

## Upgrade steps

1. Replace the repository's project files with the v2 files in this archive, preserving the repository root layout. Keep the repository private. Do not upload `.env` or any secrets.
2. Commit and push the changes to the default branch (usually `main`). If Render is connected with auto-deploy enabled, it should deploy the updated webhook service. Otherwise, trigger a manual deploy from the Render dashboard.
3. In GitHub → **Settings → Secrets and variables → Actions**, add these two new repository secrets:
   - `TELEGRAM_BOT_TOKEN` — the same BotFather token already configured in Render.
   - `ALLOWED_USER_IDS` — the same numeric Telegram user ID(s) configured in Render, comma-separated.
4. In GitHub → **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions**. The news workflow needs permission to commit `data/news_seen.json`.
5. Open **Actions → MarketPulse News Event Radar → Run workflow** once. Confirm it completes and, when it records new events, check that `data/news_seen.json` has been updated by the `github-actions[bot]` commit.
6. In Telegram, try `/events`, `/watchlist`, and `/lotcost 12.50 75`. `/status` shows the upgraded schedule.

## What stays unchanged

Keep your existing Render environment variables and GitHub secrets `RENDER_BASE_URL` and `CRON_SECRET`. You do not need a new Upstox token, Telegram bot, Render service, database, paid API or AI API.

The news radar's first run can send up to eight qualifying headlines from the previous six hours. After that, the repository-backed history suppresses repeats for ten days. This first-run catch-up is intentional; you can inspect `/events` before enabling the upgraded workflow if you prefer to review recent headlines first.

## Important limitations

Google News RSS is headline discovery, not an official exchange filing feed. The radar is not guaranteed real-time, and GitHub can delay scheduled jobs. Confirm corporate actions, results and regulatory events using the original NSE/BSE or company filing. The bot remains read-only and does not place or manage trades.
