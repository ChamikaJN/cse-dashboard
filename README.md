# CSE Signals Dashboard

A self-updating dashboard of buy/sell **screening signals** for the Colombo Stock Exchange.
It covers every listed stock (about 283) and gives short-, medium- and long-term signals, plus:

- ⚡ **Unusual trading:** volume spikes, block trades and crossings (negotiated off-book deals)
- 📢 **Announcements:** company notices linked to each stock, readable on the dashboard, with the official PDF

- Runs free on **GitHub Actions**: hourly during market hours, plus a final update at 15:20 Colombo time
- Publishes to **GitHub Pages**, so you can open it on your phone or laptop
- Sends **Telegram and/or email alerts** when a watchlist stock's signal changes
- Data source: cse.lk's public (unofficial) JSON endpoints

> Signals are a screening aid built only from price, volume and announcements. They are not financial advice.

## How it works

```
cse.lk/api ──► scripts/collect.py ──► data/history/*.json (grows every day)
                                          │
                 scripts/analyze.py ◄─────┘  indicators + 3 style scores ──► data/latest.json
                 scripts/alerts.py           signal changes ──► Telegram / email
                 index.html                  the dashboard (reads data/latest.json)
```

## One-time setup (about 10 minutes)

1. **Create the repo.** On GitHub, create a new **public** repository called `cse-dashboard`.
   Free GitHub Pages needs a public repo. Your holdings are never stored in the repo: see "Privacy" below.
   Upload all of these files to it, or let Claude push them for you.
2. **Turn on Pages.** Go to repo **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
3. **Allow the workflow to save data.** Go to **Settings → Actions → General → Workflow permissions** and choose **Read and write permissions**.
4. **Run it once.** Go to **Actions → Update CSE dashboard → Run workflow**.
   After 1–2 minutes your dashboard is live at `https://<your-username>.github.io/cse-dashboard/`.
5. **Edit your watchlist.** In `config.json`, list the symbols and pick a style for each (`short`, `medium` or `long`).

## Alerts (optional)

Add these under **Settings → Secrets and variables → Actions → New repository secret**:

| Channel | Secrets |
|---|---|
| Telegram (recommended) | `TELEGRAM_BOT_TOKEN`: message @BotFather, send `/newbot` and copy the token. `TELEGRAM_CHAT_ID`: send your bot a message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`. |
| Email | `SMTP_HOST` (e.g. smtp.gmail.com), `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD` (for Gmail, use an *app password*), `ALERT_EMAIL_TO` |

Alerts go out after the 15:20 run. The very first run only records a baseline, so you won't get a flood of messages.

## Privacy

`config.json` only holds stock symbols. Quantities and buy prices go into the dashboard's
**My portfolio** tab, which saves them in your browser only, never on GitHub.
On a different device or browser, you'll need to enter them again.

## Tuning

- `universe`: `"ALL"` (every listed stock) or `"SPSL"` (S&P SL20 only). The watchlist is always included.
- `alerts`: switch individual alert types on or off: signal changes, unusual trading, and new announcements for watchlist stocks.
- `liquidity_min_turnover_lkr`: stocks with a typical daily turnover below this are marked "Avoid (illiquid)".
- `fundamentals`: add trailing EPS per symbol (from annual or quarterly reports) to include P/E in the long-term score.
- Score thresholds (65 / 35) and factor weights are at the top of `scripts/analyze.py`.

## Good to know

- **History:** the CSE gives about 1 year of daily prices per stock. The repo saves every day after that, so history keeps growing.
- **Timing:** GitHub's scheduler can run late by 5–15 minutes at busy times. Use **Run workflow** for an instant refresh.
- **Holidays:** runs on public holidays just repeat the previous day's data. Nothing breaks.
- **If cse.lk changes its endpoints or blocks GitHub's servers,** the workflow run turns red and GitHub emails you.
  The fix is usually a small change in `scripts/cse_api.py`. As a fallback, the same scripts run on your own PC with
  `python scripts/collect.py && python scripts/analyze.py`.
- **Offline test:** `python tests/offline_run.py` runs the whole pipeline on a recorded snapshot from 8 Dec 2026.
