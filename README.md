# chaired — Navi Mumbai Budget Office Chair Finder Agent

Automated daily Python cron agent hosted on **Railway** that monitors used/refurbished ergonomic office chair listings across **Reddit** (`r/navimumbai`, `r/MumbaiMarketplace`) and **OLX India** (best-effort), filters strictly for **Navi Mumbai**, evaluates candidates using an **OpenAI-compatible LLM** (Groq / OpenRouter), deduplicates via **SQLite**, and sends a ranked daily digest to **Telegram** at **9:00 AM IST** (staying 100% silent when there are no matches).

## Features
- **Sources:** Reddit public JSON feeds/search + OLX India public search API (gracefully skips OLX if datacenter IP is blocked).
- **Strict Geo-Filter:** Accepts Navi Mumbai nodes (boosting core areas: *Seawoods, Nerul, CBD Belapur, Vashi, Sanpada, Kharghar*) and rejects Mumbai suburbs & Thane (word-boundary safe so `khar` never rejects `kharghar`).
- **Balanced Evaluation:** Accepts confirmed high-back ergonomic chairs with headrest (ideal for **6'1"**) **and** flags ambiguous move-out posts (`check photo` / `price unlisted`) so you don't miss underpriced gems.
- **Budget & Negotiation:** Target **≤ ₹3,000 INR**, accepts up to **₹4,500 INR** with a suggested negotiation angle in the Telegram card.
- **Persistent Deduplication:** SQLite database stored on a Railway Volume (`/data/chaired.db`) tracking listing ID, normalized URL, and title fingerprint.
- **Silent on Empty Days:** Sends nothing to Telegram when zero new matches are found.

## Local Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill in LLM_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
```

Dry-run without sending Telegram messages or touching the database:
```bash
python -m src.main --dry-run --no-persist
```

Run unit tests:
```bash
python -m unittest discover -s tests -v
```

## Deploying to Railway

1. Create a new Railway project from this GitHub repo.
2. Add a **Persistent Volume** mounted at `/data`.
3. Set environment variables in Railway:
   - `DB_PATH=/data/chaired.db`
   - `TELEGRAM_BOT_TOKEN` (from [@BotFather](https://t.me/BotFather))
   - `TELEGRAM_CHAT_ID` (your user ID from [@userinfobot](https://t.me/userinfobot) after sending `/start` to your bot)
   - `LLM_API_KEY` (Groq or OpenRouter API key)
   - `LLM_BASE_URL` (default: `https://api.groq.com/openai/v1`; for OpenRouter use `https://openrouter.ai/api/v1`)
   - `LLM_MODEL` (default: `openai/gpt-oss-120b`; alternative on Groq free tier: `qwen/qwen3.8-27b`)
4. `railway.toml` configures the cron schedule automatically to **`30 3 * * *` (9:00 AM IST daily)** with `restartPolicyType = "NEVER"`.

## Environment Variables
See [.env.example](.env.example) for the full list of optional tuning knobs (`TARGET_BUDGET_INR`, `MAX_NEGOTIABLE_INR`, `MIN_MATCH_SCORE`, `LOOKBACK_HOURS`, `ENABLE_OLX`, etc.).
