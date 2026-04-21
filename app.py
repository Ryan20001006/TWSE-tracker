"""
TWSE Stock Screener — Backend API
===================================
Flask API that screens Taiwan Stock Exchange (TWSE) listings for positive
technical signals (MACD, RSI, KD) and serves per-stock fundamental data.

Endpoints
---------
GET  /api/screen              – screener results (cached 10 min)
GET  /api/stock/<code>        – fundamentals + latest indicators
GET  /api/stock/<code>/chart  – OHLCV + indicator series for chart
GET  /api/watchlist           – current watchlist
POST /api/watchlist/<code>    – add to watchlist  { "name": "..." }
DELETE /api/watchlist/<code>  – remove from watchlist
"""

import os, json, threading, math
from datetime import datetime
from flask import Flask, jsonify, send_from_directory, request
from flask_cors import CORS
import yfinance as yf
import pandas as pd
import numpy as np
import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── Fallback: major TWSE stocks when API is unavailable ──────────────────────
FALLBACK_STOCKS = [
    ("2330","台積電"),("2317","鴻海"),("2454","聯發科"),("2308","台達電"),
    ("2382","廣達"),("3008","大立光"),("2881","富邦金"),("2882","國泰金"),
    ("2412","中華電"),("3711","日月光投控"),("2303","聯電"),("2357","華碩"),
    ("2395","研華"),("2379","瑞昱"),("2912","統一超"),("1301","台塑"),
    ("1303","南亞"),("1326","台化"),("2002","中鋼"),("2207","和泰車"),
    ("2884","玉山金"),("2886","兆豐金"),("2891","中信金"),("2892","第一金"),
    ("5880","合庫金"),("2883","開發金"),("2887","台新金"),("2885","元大金"),
    ("2890","永豐金"),("2888","新光金"),("3045","台灣大"),("4904","遠傳"),
    ("2409","友達"),("2408","南亞科"),("3034","聯詠"),("2337","旺宏"),
    ("2376","技嘉"),("2377","微星"),("2360","致茂"),("3037","欣興"),
    ("2327","國巨"),("2385","群光"),("2474","可成"),("2迷4","—"),
    ("2049","上銀"),("6505","台塑化"),("1216","統一"),("2105","正新"),
    ("2352","佳世達"),("2353","宏碁"),("2356","英業達"),("2371","大同"),
    ("2388","威盛"),("2392","正崴"),("2393","億光"),("2404","漢唐"),
    ("2406","國碁"),("2451","創見"),("2458","義隆"),("2492","華新科"),
    ("2498","宏達電"),("3006","晶豪科"),("3017","奇鋐"),("3019","亞光"),
    ("3022","威強電"),("3024","憶聲"),("3026","禾伸堂"),("3031","佰鴻"),
    ("3032","偉訓"),("3036","文曄"),("3042","晶技"),("3044","健鼎"),
    ("3046","建碁"),("3048","益登"),("3051","力特"),("3052","夆典"),
    ("3054","立積"),("3057","喬鼎"),("3058","立德"),("3059","華晶科"),
    ("3060","銘異"),("3062","建漢"),("3064","泰鼎"),("3065","天福"),
    ("6415","矽力-KY"),("6488","環球晶"),("6770","力積電"),("8詣046","—"),
    ("2231","為升"),("2204","中華"),("1102","亞泥"),("1101","台泥"),
    ("2912","統一超"),("2823","中壽"),("2801","彰銀"),("5876","上海商銀"),
]
# Filter out placeholder entries
FALLBACK_STOCKS = [(c, n) for c, n in FALLBACK_STOCKS if len(c) == 4 and c.isdigit()]

# ─────────────────────────────────────────────────────────────────────────────
# App setup
# ─────────────────────────────────────────────────────────────────────────────
app = Flask(__name__, static_folder="static")
CORS(app)

WATCHLIST_FILE = os.path.join(os.path.dirname(__file__), "watchlist.json")

# ─────────────────────────────────────────────────────────────────────────────
# Cache (simple in-memory)
# ─────────────────────────────────────────────────────────────────────────────
_cache: dict = {"screen": None, "screen_time": None}
_lock = threading.Lock()
CACHE_TTL = 600  # seconds


# ─────────────────────────────────────────────────────────────────────────────
# JSON helpers
# ─────────────────────────────────────────────────────────────────────────────
def _safe(v):
    """Convert numpy/pandas scalar to plain Python; NaN/Inf → None."""
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if (math.isnan(v) or math.isinf(v)) else float(v)
    return v


def _clean_series(s: pd.Series, decimals=4) -> list:
    return [
        None if (v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))))
        else round(float(v), decimals)
        for v in s
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Technical indicator functions
# ─────────────────────────────────────────────────────────────────────────────
def calc_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta).clip(lower=0).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def calc_macd(close: pd.Series, fast=12, slow=26, sig_period=9):
    ema_f = close.ewm(span=fast, adjust=False).mean()
    ema_s = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_f - ema_s
    signal_line = macd_line.ewm(span=sig_period, adjust=False).mean()
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def calc_kd(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 9):
    """Taiwan-style KD with 1/3 smoothing (ewm com=2)."""
    ll = low.rolling(n).min()
    hh = high.rolling(n).max()
    rsv = (close - ll) / (hh - ll).replace(0, np.nan) * 100
    k = rsv.ewm(com=2, adjust=False).mean()
    d = k.ewm(com=2, adjust=False).mean()
    return k, d


def detect_signals(hist: pd.DataFrame) -> list:
    """
    Return list of precise crossover-only signal dicts.
    Each dict has: type, key, detail, strength

    Signal keys (used by frontend filter):
      macd_hist_cross   – MACD histogram flips negative→positive
      macd_line_cross   – MACD line crosses above Signal line
      rsi_cross30       – RSI crosses up through 30 (oversold recovery)
      rsi_cross50       – RSI crosses up through 50 (momentum flip)
      kd_cross_low      – KD golden cross while D < 30 (oversold zone)
      kd_cross          – KD golden cross (any zone)
      price_cross_ma20  – Close crosses above MA20
      price_cross_ma60  – Close crosses above MA60
    """
    if len(hist) < 60:
        return []

    c, h, l = hist["Close"], hist["High"], hist["Low"]
    r        = calc_rsi(c)
    ml, ms, mh = calc_macd(c)
    kl, dl   = calc_kd(h, l, c)
    ma20     = c.rolling(20).mean()
    ma60     = c.rolling(60).mean()
    out = []

    # ── MACD ──────────────────────────────────────────────────────────────────
    # 1. Histogram zero-cross: bars flip from negative to positive
    if not mh.iloc[-2:].isna().any():
        if mh.iloc[-2] < 0 and mh.iloc[-1] >= 0:
            out.append({
                "key": "macd_hist_cross",
                "type": "MACD",
                "detail": f"Histogram turned positive ({mh.iloc[-1]:+.3f})",
                "strength": "strong",
            })

    # 2. MACD line crosses above Signal line (golden cross)
    if not ml.iloc[-2:].isna().any() and not ms.iloc[-2:].isna().any():
        if ml.iloc[-2] <= ms.iloc[-2] and ml.iloc[-1] > ms.iloc[-1]:
            out.append({
                "key": "macd_line_cross",
                "type": "MACD",
                "detail": f"MACD line crossed above Signal ({ml.iloc[-1]:.3f} > {ms.iloc[-1]:.3f})",
                "strength": "strong",
            })

    # ── RSI ───────────────────────────────────────────────────────────────────
    if not r.iloc[-2:].isna().any():
        rv, rp = float(r.iloc[-1]), float(r.iloc[-2])

        # 3. Oversold recovery: RSI crosses back above 30
        if rp < 30 and rv >= 30:
            out.append({
                "key": "rsi_cross30",
                "type": "RSI",
                "detail": f"Crossed above 30 from oversold ({rv:.1f})",
                "strength": "strong",
            })

        # 4. Momentum flip: RSI crosses above 50 (bearish→bullish territory)
        elif rp < 50 and rv >= 50:
            out.append({
                "key": "rsi_cross50",
                "type": "RSI",
                "detail": f"Crossed above 50, momentum turning bullish ({rv:.1f})",
                "strength": "moderate",
            })

    # ── KD ────────────────────────────────────────────────────────────────────
    if not kl.iloc[-2:].isna().any() and not dl.iloc[-2:].isna().any():
        kv  = float(kl.iloc[-1]);  dv  = float(dl.iloc[-1])
        kp  = float(kl.iloc[-2]);  dp  = float(dl.iloc[-2])

        if kp <= dp and kv > dv:        # K just crossed above D
            if dv < 30:
                # 5. Golden cross in oversold zone — highest quality signal
                out.append({
                    "key": "kd_cross_low",
                    "type": "KD",
                    "detail": f"Golden cross in oversold zone (K={kv:.1f}, D={dv:.1f})",
                    "strength": "strong",
                })
            else:
                # 6. Golden cross in any zone
                out.append({
                    "key": "kd_cross",
                    "type": "KD",
                    "detail": f"Golden cross (K={kv:.1f} crossed above D={dv:.1f})",
                    "strength": "moderate",
                })

    # ── Price vs Moving Average ───────────────────────────────────────────────
    if not ma20.iloc[-2:].isna().any():
        cp, pp_ = float(c.iloc[-1]), float(c.iloc[-2])
        m20c, m20p = float(ma20.iloc[-1]), float(ma20.iloc[-2])

        # 7. Close crosses above MA20
        if pp_ <= m20p and cp > m20c:
            out.append({
                "key": "price_cross_ma20",
                "type": "Price",
                "detail": f"Closed above MA20 ({m20c:.1f})",
                "strength": "moderate",
            })

    if not ma60.iloc[-2:].isna().any():
        cp, pp_ = float(c.iloc[-1]), float(c.iloc[-2])
        m60c, m60p = float(ma60.iloc[-1]), float(ma60.iloc[-2])

        # 8. Close crosses above MA60
        if pp_ <= m60p and cp > m60c:
            out.append({
                "key": "price_cross_ma60",
                "type": "Price",
                "detail": f"Closed above MA60 ({m60c:.1f})",
                "strength": "strong",
            })

    return out


# ─────────────────────────────────────────────────────────────────────────────
# TWSE data helpers
# ─────────────────────────────────────────────────────────────────────────────
def fetch_twse_companies() -> dict:
    """Return dict { code: {name_tw, industry} } from TWSE open API."""
    try:
        r = requests.get(
            "https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
            timeout=15, verify=False           # bypass macOS SSL cert issue
        )
        return {
            x["公司代號"]: {
                "name_tw": x.get("公司名稱", ""),
                "industry": x.get("產業類別", "N/A"),
                "listed_date": x.get("上市日期", "N/A"),
            }
            for x in r.json()
            if "公司代號" in x
        }
    except Exception as e:
        print(f"[WARN] twse_companies: {e}")
        return {}


def fetch_active_stocks(n: int = 150) -> list:
    """Return top-N TWSE stocks sorted by today's trading volume.
    Falls back to a hardcoded list of major stocks if API is unavailable."""
    try:
        r = requests.get(
            "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
            timeout=15, verify=False           # bypass macOS SSL cert issue
        )
        rows = []
        for x in r.json():
            code = x.get("Code", "")
            if len(code) != 4 or not code.isdigit():
                continue
            try:
                rows.append({
                    "code": code,
                    "name": x.get("Name", code),
                    "volume": int(x.get("TradeVolume", "0").replace(",", "")),
                })
            except Exception:
                pass
        if rows:
            rows.sort(key=lambda x: x["volume"], reverse=True)
            print(f"[INFO] TWSE API: {len(rows)} stocks fetched")
            return rows[:n]
        raise ValueError("Empty response from TWSE API")
    except Exception as e:
        print(f"[WARN] TWSE API unavailable ({e}), using fallback stock list")
        return [{"code": c, "name": n_} for c, n_ in FALLBACK_STOCKS]


# ─────────────────────────────────────────────────────────────────────────────
# Watchlist helpers
# ─────────────────────────────────────────────────────────────────────────────
def _load_watchlist() -> list:
    if os.path.exists(WATCHLIST_FILE):
        with open(WATCHLIST_FILE) as f:
            return json.load(f)
    return []


def _save_watchlist(wl: list):
    with open(WATCHLIST_FILE, "w") as f:
        json.dump(wl, f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# API Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/screen")
def screen():
    """Screen top TWSE stocks for positive technical signals."""
    force = request.args.get("force", "false").lower() == "true"

    with _lock:
        if (
            not force
            and _cache["screen"] is not None
            and _cache["screen_time"] is not None
            and (datetime.now() - _cache["screen_time"]).seconds < CACHE_TTL
        ):
            return jsonify({
                "cached": True,
                "screened_at": _cache["screen_time"].isoformat(),
                "count": len(_cache["screen"]),
                "results": _cache["screen"],
            })

    print("[INFO] Running full screener...")
    companies = fetch_twse_companies()
    stocks = fetch_active_stocks(150)
    results = []

    for st in stocks:
        code = st["code"]
        try:
            ticker = yf.Ticker(f"{code}.TW")
            hist = ticker.history(period="6mo")
            if hist.empty or len(hist) < 35:
                continue

            sigs = detect_signals(hist)
            if not sigs:
                continue

            c = hist["Close"]
            rv = calc_rsi(c).iloc[-1]
            ml, ms, _ = calc_macd(c)
            kl, dl = calc_kd(hist["High"], hist["Low"], c)

            lp = float(c.iloc[-1])
            pp = float(c.iloc[-2])
            change_pct = (lp - pp) / pp * 100 if pp else 0

            co = companies.get(code, {})
            results.append({
                "code": code,
                "name": st["name"],
                "price": round(lp, 2),
                "change_pct": round(change_pct, 2),
                "volume": st["volume"],
                "signals": sigs,
                "indicators": {
                    "rsi": _safe(rv),
                    "macd": _safe(ml.iloc[-1]),
                    "macd_signal": _safe(ms.iloc[-1]),
                    "k": _safe(kl.iloc[-1]),
                    "d": _safe(dl.iloc[-1]),
                },
                "industry": co.get("industry", "N/A"),
                "strong": sum(1 for s in sigs if s["strength"] == "strong"),
            })
        except Exception as e:
            print(f"[WARN] {code}: {e}")

    results.sort(key=lambda x: (-x["strong"], -x["change_pct"]))
    screened_at = datetime.now()

    # Only cache if we actually got results (don't freeze on an empty run)
    if results:
        with _lock:
            _cache["screen"] = results
            _cache["screen_time"] = screened_at

    print(f"[INFO] Screener done. {len(results)} stocks with signals.")
    return jsonify({
        "cached": False,
        "screened_at": screened_at.isoformat(),
        "count": len(results),
        "results": results,
    })


@app.route("/api/stock/<code>")
def stock_detail(code: str):
    """Return fundamentals + latest technical indicators for one stock."""
    try:
        ticker = yf.Ticker(f"{code}.TW")
        info = ticker.info
        hist = ticker.history(period="1y")

        if hist.empty:
            return jsonify({"error": "No price data"}), 404

        c = hist["Close"]
        h_hi = hist["High"]
        h_lo = hist["Low"]

        rv = calc_rsi(c).iloc[-1]
        ml, ms, _ = calc_macd(c)
        kl, dl = calc_kd(h_hi, h_lo, c)

        lp = float(c.iloc[-1])
        pp = float(c.iloc[-2])
        change_pct = (lp - pp) / pp * 100 if pp else 0

        companies = fetch_twse_companies()
        co = companies.get(code, {})

        def fi(key, default=None):
            return _safe(info.get(key, default))

        return jsonify({
            "code": code,
            "name": info.get("longName") or co.get("name_tw") or code,
            "name_tw": co.get("name_tw", ""),
            "industry": co.get("industry") or info.get("industry", "N/A"),
            "sector": info.get("sector", "N/A"),
            "description": info.get("longBusinessSummary", ""),
            "website": info.get("website", ""),
            "price": round(lp, 2),
            "prev_close": round(pp, 2),
            "change_pct": round(change_pct, 2),
            # fundamentals
            "market_cap": fi("marketCap"),
            "pe_ratio": fi("trailingPE"),
            "forward_pe": fi("forwardPE"),
            "eps": fi("trailingEps"),
            "dividend_yield": fi("dividendYield"),
            "revenue": fi("totalRevenue"),
            "gross_margin": fi("grossMargins"),
            "operating_margin": fi("operatingMargins"),
            "net_margin": fi("profitMargins"),
            "roe": fi("returnOnEquity"),
            "roa": fi("returnOnAssets"),
            "debt_to_equity": fi("debtToEquity"),
            "current_ratio": fi("currentRatio"),
            "week_52_high": fi("fiftyTwoWeekHigh"),
            "week_52_low": fi("fiftyTwoWeekLow"),
            "avg_volume": fi("averageVolume"),
            "beta": fi("beta"),
            "shares_outstanding": fi("sharesOutstanding"),
            # indicators
            "indicators": {
                "rsi": _safe(rv),
                "macd": _safe(ml.iloc[-1]),
                "macd_signal": _safe(ms.iloc[-1]),
                "k": _safe(kl.iloc[-1]),
                "d": _safe(dl.iloc[-1]),
            },
            "listed_date": co.get("listed_date", "N/A"),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/stock/<code>/chart")
def stock_chart(code: str):
    """Return OHLCV + indicator time series for chart rendering."""
    period = request.args.get("period", "6mo")
    try:
        ticker = yf.Ticker(f"{code}.TW")
        hist = ticker.history(period=period)

        if hist.empty:
            return jsonify({"error": "No data"}), 404

        c = hist["Close"]
        h_hi = hist["High"]
        h_lo = hist["Low"]
        vol = hist["Volume"]

        rv = calc_rsi(c)
        ml, ms, mh = calc_macd(c)
        kl, dl = calc_kd(h_hi, h_lo, c)
        ma20 = c.rolling(20).mean()
        ma60 = c.rolling(60).mean()
        ma5  = c.rolling(5).mean()

        dates = [d.strftime("%Y-%m-%d") for d in hist.index]

        return jsonify({
            "dates": dates,
            "ohlc": {
                "open":  _clean_series(hist["Open"], 2),
                "high":  _clean_series(h_hi, 2),
                "low":   _clean_series(h_lo, 2),
                "close": _clean_series(c, 2),
            },
            "volume": [int(v) for v in vol],
            "indicators": {
                "ma5":          _clean_series(ma5, 2),
                "ma20":         _clean_series(ma20, 2),
                "ma60":         _clean_series(ma60, 2),
                "rsi":          _clean_series(rv, 2),
                "macd":         _clean_series(ml, 4),
                "macd_signal":  _clean_series(ms, 4),
                "macd_hist":    _clean_series(mh, 4),
                "k":            _clean_series(kl, 2),
                "d":            _clean_series(dl, 2),
            },
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Watchlist ────────────────────────────────────────────────────────────────

@app.route("/api/watchlist", methods=["GET"])
def get_watchlist():
    return jsonify(_load_watchlist())


@app.route("/api/watchlist/<code>", methods=["POST", "DELETE"])
def mutate_watchlist(code: str):
    wl = _load_watchlist()
    if request.method == "POST":
        name = (request.get_json(silent=True) or {}).get("name", code)
        if not any(x["code"] == code for x in wl):
            wl.append({"code": code, "name": name})
    else:
        wl = [x for x in wl if x["code"] != code]
    _save_watchlist(wl)
    return jsonify({"ok": True, "watchlist": wl})


# ── Static / SPA fallback ────────────────────────────────────────────────────

@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_static(path: str):
    full = os.path.join(app.static_folder, path)
    if path and os.path.exists(full):
        return send_from_directory(app.static_folder, path)
    return send_from_directory(app.static_folder, "index.html")


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 60)
    print("  TWSE Stock Screener  →  http://localhost:5000")
    print("=" * 60)
    app.run(debug=True, port=5000, use_reloader=False)
