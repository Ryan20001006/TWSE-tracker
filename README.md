# TWSE Stock Screener

A web app that screens Taiwan Stock Exchange (TWSE) listings for positive technical signals and displays per-stock fundamentals with interactive charts.

## Features

- **Technical screener** — scans the top 150 TWSE stocks by volume for bullish crossover signals
- **Signals detected:** MACD histogram/line cross, RSI oversold recovery (30) and momentum flip (50), KD golden cross (oversold zone and general), price cross above MA20/MA60
- **Stock detail view** — fundamentals (P/E, EPS, margins, ROE, etc.) + live indicator readings
- **Interactive charts** — OHLCV candlestick with MA5/20/60, RSI, MACD, and KD panels
- **Watchlist** — add/remove stocks, persisted locally in `watchlist.json`
- **10-minute cache** on screener results to avoid hammering the TWSE API

## Requirements

- Python 3.9+
- Dependencies listed in `requirements.txt`

## Setup

```bash
# 1. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the app
python app.py
```

Then open [http://localhost:5000](http://localhost:5000) in your browser.

Alternatively, use the provided start script:

```bash
bash start.sh
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/screen` | Run screener; returns stocks with active signals |
| GET | `/api/screen?force=true` | Bypass cache and re-run screener |
| GET | `/api/stock/<code>` | Fundamentals + latest indicators for one stock |
| GET | `/api/stock/<code>/chart` | OHLCV + indicator time series for chart rendering |
| GET | `/api/watchlist` | Retrieve current watchlist |
| POST | `/api/watchlist/<code>` | Add stock to watchlist |
| DELETE | `/api/watchlist/<code>` | Remove stock from watchlist |

## Data Sources

- **Price & fundamentals:** [yfinance](https://github.com/ranaroussi/yfinance) (Yahoo Finance)
- **Stock listings & industry:** [TWSE Open API](https://openapi.twse.com.tw/)

## Notes

- SSL verification is disabled for TWSE API requests due to a known macOS certificate issue. This only affects calls to `openapi.twse.com.tw`.
- If the TWSE API is unavailable, the screener falls back to a hardcoded list of ~80 major TWSE stocks.
- `watchlist.json` is created automatically on first use and is not tracked by git.

## .gitignore recommendation

Add the following to avoid committing generated files:

```
venv/
watchlist.json
__pycache__/
*.pyc
```
