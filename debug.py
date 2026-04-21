"""
診斷腳本 — 找出篩選器無結果的原因
執行方式：
  source venv/bin/activate
  python3 debug.py
"""
import sys, math
import requests, yfinance as yf
import pandas as pd
import numpy as np

def calc_rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta).clip(lower=0).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)

def calc_macd(close, fast=12, slow=26, sig=9):
    ef = close.ewm(span=fast, adjust=False).mean()
    es = close.ewm(span=slow, adjust=False).mean()
    m = ef - es
    s = m.ewm(span=sig, adjust=False).mean()
    return m, s, m - s

def calc_kd(high, low, close, n=9):
    ll = low.rolling(n).min()
    hh = high.rolling(n).max()
    rsv = (close - ll) / (hh - ll).replace(0, np.nan) * 100
    k = rsv.ewm(com=2, adjust=False).mean()
    d = k.ewm(com=2, adjust=False).mean()
    return k, d

print("=" * 60)
print("Step 1: 測試 TWSE OpenAPI")
print("=" * 60)
try:
    r = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=15)
    data = r.json()
    stocks = [x for x in data if len(x.get("Code",""))==4 and x.get("Code","").isdigit()]
    stocks.sort(key=lambda x: int(x.get("TradeVolume","0").replace(",","") or 0), reverse=True)
    print(f"✅ 取得 {len(stocks)} 檔股票，成交量前 5：")
    for s in stocks[:5]:
        print(f"   {s['Code']} {s['Name']}  成交量={s.get('TradeVolume','?')}")
except Exception as e:
    print(f"❌ TWSE API 失敗: {e}")
    stocks = []

print()
print("=" * 60)
print("Step 2: 測試 yfinance (用台積電 2330)")
print("=" * 60)
try:
    t = yf.Ticker("2330.TW")
    hist = t.history(period="6mo")
    print(f"✅ 取得 {len(hist)} 個交易日")
    print(f"   最新收盤：{hist['Close'].iloc[-1]:.2f}")
    print(f"   日期範圍：{hist.index[0].date()} ~ {hist.index[-1].date()}")
except Exception as e:
    print(f"❌ yfinance 失敗: {e}")
    sys.exit(1)

print()
print("=" * 60)
print("Step 3: 計算技術指標 (2330)")
print("=" * 60)
c = hist['Close']
h = hist['High']
l = hist['Low']

rsi = calc_rsi(c)
ml, ms, mh = calc_macd(c)
k, d = calc_kd(h, l, c)

print(f"RSI(14):     {rsi.iloc[-1]:.2f}")
print(f"MACD:        {ml.iloc[-1]:.4f}")
print(f"Signal:      {ms.iloc[-1]:.4f}")
print(f"Histogram:   {mh.iloc[-1]:.4f} (前一日: {mh.iloc[-2]:.4f})")
print(f"K:           {k.iloc[-1]:.2f}")
print(f"D:           {d.iloc[-1]:.2f}")

# Show what signals would fire
print()
print("訊號判斷：")
sigs = []
if mh.iloc[-2] < 0 <= mh.iloc[-1]:
    sigs.append("  🟡 MACD [Strong] Histogram turned positive")
elif mh.iloc[-1] > 0 and ml.iloc[-1] > ms.iloc[-1]:
    sigs.append("  🔵 MACD [Moderate] MACD above signal")
else:
    sigs.append(f"  ⚪ MACD 無訊號 (hist={mh.iloc[-1]:.4f}, 前日={mh.iloc[-2]:.4f})")

rv = rsi.iloc[-1]
rp = rsi.iloc[-2]
if rp < 30 <= rv:
    sigs.append(f"  🟡 RSI [Strong] Oversold recovery ({rv:.1f})")
elif 40 <= rv <= 60:
    sigs.append(f"  🔵 RSI [Moderate] Bullish zone ({rv:.1f})")
elif rv < 30:
    sigs.append(f"  🟡 RSI [Watch] Oversold ({rv:.1f})")
else:
    sigs.append(f"  ⚪ RSI 無訊號 ({rv:.1f})")

kv, dv = k.iloc[-1], d.iloc[-1]
kp, dp = k.iloc[-2], d.iloc[-2]
if kp <= dp and kv > dv:
    sigs.append(f"  🟡 KD [Strong] Golden Cross K={kv:.1f} D={dv:.1f}")
elif kv > dv and kv < 50:
    sigs.append(f"  🔵 KD [Moderate] K above D low zone ({kv:.1f}/{dv:.1f})")
else:
    sigs.append(f"  ⚪ KD 無訊號 (K={kv:.1f}, D={dv:.1f})")

for s in sigs:
    print(s)

print()
print("=" * 60)
print("Step 4: 快速掃描前 10 檔（看哪些有訊號）")
print("=" * 60)
if not stocks:
    print("⚠️  TWSE API 無資料，改用預設清單")
    stocks = [{"Code": c, "Name": n} for c,n in [
        ("2330","台積電"),("2317","鴻海"),("2454","聯發科"),
        ("2308","台達電"),("2382","廣達"),("3008","大立光"),
        ("2881","富邦金"),("2412","中華電"),("3711","日月光投控"),("2303","聯電")
    ]]

found = 0
for st in stocks[:10]:
    code = st["Code"]
    try:
        t2 = yf.Ticker(f"{code}.TW")
        h2 = t2.history(period="6mo")
        if len(h2) < 35:
            print(f"  {code} 資料不足 ({len(h2)} 筆)")
            continue
        c2, hi2, lo2 = h2['Close'], h2['High'], h2['Low']
        rsi2 = calc_rsi(c2)
        ml2, ms2, mh2 = calc_macd(c2)
        k2, d2 = calc_kd(hi2, lo2, c2)
        rv2 = rsi2.iloc[-1]
        signals = []
        if mh2.iloc[-2] < 0 <= mh2.iloc[-1]: signals.append("MACD★")
        elif mh2.iloc[-1] > 0: signals.append("MACD")
        if 30 <= rv2 < 50 and rsi2.iloc[-2] < 30: signals.append("RSI★")
        elif 40 <= rv2 <= 60: signals.append("RSI")
        if k2.iloc[-2] <= d2.iloc[-2] and k2.iloc[-1] > d2.iloc[-1]: signals.append("KD★")
        elif k2.iloc[-1] > d2.iloc[-1] and k2.iloc[-1] < 50: signals.append("KD")
        status = "✅ " + " | ".join(signals) if signals else "—"
        print(f"  {code} {st.get('Name','')}  RSI={rv2:.1f}  K={k2.iloc[-1]:.1f}  {status}")
        if signals: found += 1
    except Exception as e:
        print(f"  {code} 錯誤: {e}")

print()
print(f"前 10 檔中有訊號：{found} 檔")
print()
print("=" * 60)
print("診斷完成。請把以上輸出貼給 Claude。")
print("=" * 60)
