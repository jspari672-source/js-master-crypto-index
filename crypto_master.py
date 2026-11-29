import os
import json
import datetime as dt
import xml.etree.ElementTree as ET
import pandas as pd
import yfinance as yf
import requests

CFG = {
    "telegram_token": "8931332082:AAGJjldXIwqDQTudK8sMEqlyYhZOjCstsy0",
    "default_chat_id": "8614440597",
    "state_file": "crypto_master_live_state.json",
    "usdt_inr": 86.5,
    "min_vol_ratio": 1.8,
    "whale_vol_ratio": 3.0,
    "sl_pct": 0.03,
    "t1_pct": 0.06,
    "t2_pct": 0.10,
}

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

COINS = {
    "BTC-USD": "Layer-1 / King", "ETH-USD": "Layer-1 / Smart Contract",
    "SOL-USD": "Layer-1 / High Speed", "BNB-USD": "Exchange / Layer-1",
    "XRP-USD": "Payments", "ADA-USD": "Layer-1",
    "DOGE-USD": "Meme / Payments", "AVAX-USD": "Layer-1",
    "LINK-USD": "Oracle / DeFi", "DOT-USD": "Interoperability",
    "SUI-USD": "Layer-1 / Move", "APT-USD": "Layer-1 / Move",
    "NEAR-USD": "AI / Layer-1", "RENDER-USD": "AI / GPU",
    "FET-USD": "AI / Agents", "INJ-USD": "DeFi / Layer-1",
    "ARB-USD": "Layer-2 / ETH", "OP-USD": "Layer-2 / ETH",
    "UNI-USD": "DeFi / DEX", "AAVE-USD": "DeFi / Lending",
    "ATOM-USD": "Cosmos Ecosystem", "LTC-USD": "Payments",
    "BCH-USD": "Payments", "TON-USD": "Telegram Ecosystem",
    "TRX-USD": "Payments / Stablecoin", "SHIB-USD": "Meme",
    "PEPE-USD": "Meme", "WIF-USD": "Solana Meme",
    "BONK-USD": "Solana Meme", "SEI-USD": "Layer-1 / Trading"
}

CRYPTO_INDICES = {
    "BTC-USD": "BITCOIN (BTC)",
    "ETH-USD": "ETHEREUM (ETH)",
    "SOL-USD": "SOLANA (SOL)",
    "BNB-USD": "BINANCE (BNB)",
    "XRP-USD": "RIPPLE (XRP)"
}

NEWS_KEYWORDS = [
    "sec", "etf", "fed", "rate", "hack", "ban", "binance", "blackrock",
    "bitcoin", "ethereum", "surge", "crash", "rally", "dump", "whale",
    "approval", "regulation", "trump", "powell", "record", "all-time"
]

def now_ist():
    return dt.datetime.now(IST).replace(tzinfo=None)

def get_active_chat_ids():
    ids = {str(CFG["default_chat_id"])}
    try:
        r = requests.get(f"https://api.telegram.org/bot{CFG['telegram_token']}/getUpdates", timeout=10).json()
        for item in r.get("result", []):
            cid = item.get("message", {}).get("chat", {}).get("id")
            if cid:
                ids.add(str(cid))
    except Exception:
        pass
    return list(ids)

def notify(msg, chat_ids):
    print(f"[{now_ist():%d-%b %I:%M %p}]\n{msg}\n")
    for cid in chat_ids:
        try:
            requests.post(
                f"https://api.telegram.org/bot{CFG['telegram_token']}/sendMessage",
                data={"chat_id": cid, "text": msg},
                timeout=15,
            )
        except Exception as e:
            print("Telegram error:", e)

def load_state():
    default = {
        "init": False,
        "morning_date": "",
        "night_date": "",
        "seen_news": [],
        "alerted_cooldown": {},
        "active_trades": {}
    }
    if os.path.exists(CFG["state_file"]):
        try:
            with open(CFG["state_file"]) as f:
                return {**default, **json.load(f)}
        except Exception:
            pass
    return default

def save_state(state):
    state["seen_news"] = state["seen_news"][-50:]
    with open(CFG["state_file"], "w") as f:
        json.dump(state, f, indent=2)

def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, 1e-9)
    return 100 - (100 / (1 + rs))

def fmt_price(p):
    if p >= 100:
        return f"${p:,.2f}"
    elif p >= 1:
        return f"${p:,.4f}"
    else:
        return f"${p:,.6f}"

def check_breaking_crypto_news(state, chat_ids):
    feeds = [
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "https://cointelegraph.com/rss"
    ]
    alerts = []
    for url in feeds:
        try:
            r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:5]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not title or title in state["seen_news"]:
                    continue
                state["seen_news"].append(title)
                if any(k in title.lower() for k in NEWS_KEYWORDS):
                    alerts.append(f"• {title}\n  🔗 {link}")
        except Exception:
            pass

    if alerts:
        notify(
            "📰 BREAKING CRYPTO MARKET NEWS ALERT\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            + "\n\n".join(alerts[:3]),
            chat_ids
        )

def get_crypto_index_summary():
    lines = ["🌐 GLOBAL CRYPTO INDEX MARKET A-TO-Z", "━━━━━━━━━━━━━━━━━━━━━━"]
    btc_chg = 0.0
    alt_chgs = []

    for ticker, name in CRYPTO_INDICES.items():
        try:
            df = yf.download(ticker, period="3d", interval="1h", progress=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if len(df) >= 25:
                prev_24h = float(df["Close"].iloc[-25])
                curr = float(df["Close"].iloc[-1])
                chg = ((curr - prev_24h) / prev_24h) * 100
                if ticker == "BTC-USD":
                    btc_chg = chg
                else:
                    alt_chgs.append(chg)
                icon = "🟢" if chg >= 0 else "🔴"
                lines.append(f"{icon} {name}: {fmt_price(curr)} ({chg:+.2f}%)")
        except Exception:
            pass

    avg_alt = sum(alt_chgs) / len(alt_chgs) if alt_chgs else 0.0
    if btc_chg > 1.5 and avg_alt > btc_chg:
        mood = "STRONG ALTSEASON (High Buying)"
    elif btc_chg > 0.5:
        mood = "BULLISH (Uptrend Active)"
    elif btc_chg < -1.5:
        mood = "BEARISH / SELLING PRESSURE"
    else:
        mood = "SIDEWAYS / CONSOLIDATION"

    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🧭 Market Mood: {mood}")
    lines.append(f"📊 24h Altcoin Avg Move: {avg_alt:+.2f}%")
    return "\n".join(lines)

def analyze_coin(ticker, category):
    try:
        df = yf.download(ticker, period="14d", interval="1h", progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if len(df) < 210:
            return None

        close = df["Close"]
        high = df["High"]
        low = df["Low"]
        vol = df["Volume"]

        curr_price = float(close.iloc[-1])
        prev_1h = float(close.iloc[-2])
        prev_24h = float(close.iloc[-25])
        chg_1h = ((curr_price - prev_1h) / prev_1h) * 100
        chg_24h = ((curr_price - prev_24h) / prev_24h) * 100

        ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
        ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
        ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])
        rsi = float(compute_rsi(close, 14).iloc[-1])

        avg_vol_20 = float(vol.iloc[-21:-1].mean())
        curr_vol = float(vol.iloc[-1])
        vol_ratio = curr_vol / avg_vol_20 if avg_vol_20 > 0 else 0

        high_14d = float(high.max())
        low_14d = float(low.min())
        prev_20h_high = float(high.iloc[-21:-1].max())
        prev_20h_low = float(low.iloc[-21:-1].min())

        side = None
        trigger_type = "CONFIRMED TECHNICAL BREAKOUT"

        if (curr_price > ema20 > ema50) and (curr_price > ema200) and (55 <= rsi <= 72) and (chg_24h >= 2.0):
            if (curr_price >= prev_20h_high * 0.996) and (vol_ratio >= CFG["min_vol_ratio"]):
                side = "BUY"
        elif (curr_price < ema20 < ema50) and (curr_price < ema200) and (28 <= rsi <= 45) and (chg_24h <= -2.0):
            if (curr_price <= prev_20h_low * 1.004) and (vol_ratio >= CFG["min_vol_ratio"]):
                side = "SELL"

        if not side and vol_ratio >= CFG["whale_vol_ratio"] and abs(chg_1h) >= 3.5:
            side = "BUY" if chg_1h > 0 else "SELL"
            trigger_type = "🚨 BIG NEWS / WHALE VOLUME SHOCK"

        if side:
            if side == "BUY":
                sl = curr_price * (1 - CFG["sl_pct"])
                t1 = curr_price * (1 + CFG["t1_pct"])
                t2 = curr_price * (1 + CFG["t2_pct"])
            else:
                sl = curr_price * (1 + CFG["sl_pct"])
                t1 = curr_price * (1 - CFG["t1_pct"])
                t2 = curr_price * (1 - CFG["t2_pct"])

            return {
                "side": side,
                "trigger": trigger_type,
                "symbol": ticker.replace("-USD", "/USDT"),
                "category": category,
                "price": curr_price,
                "inr_price": round(curr_price * CFG["usdt_inr"], 2),
                "chg_1h": round(chg_1h, 2),
                "chg_24h": round(chg_24h, 2),
                "rsi": round(rsi, 1),
                "vol_ratio": round(vol_ratio, 1),
                "ema20": ema20,
                "ema50": ema50,
                "ema200": ema200,
                "high_14d": high_14d,
                "low_14d": low_14d,
                "support": prev_20h_low,
                "resistance": prev_20h_high,
                "sl": sl,
                "t1": t1,
                "t2": t2,
            }
    except Exception:
        pass
    return None

def track_crypto_trades(state, chat_ids):
    closed = []
    trades = state.get("active_trades", {})
    for ticker, trade in list(trades.items()):
        try:
            df = yf.download(ticker, period="1d", interval="15m", progress=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if df.empty:
                continue
            ltp = float(df["Close"].iloc[-1])
            sym = ticker.replace("-USD", "/USDT")
            side = trade.get("side", "BUY")

            t1_hit = (ltp >= trade["t1"]) if side == "BUY" else (ltp <= trade["t1"])
            t2_hit = (ltp >= trade["t2"]) if side == "BUY" else (ltp <= trade["t2"])
            sl_hit = (ltp <= trade["sl"]) if side == "BUY" else (ltp >= trade["sl"])

            if t1_hit and not trade.get("t1_hit"):
                trade["t1_hit"] = True
                notify(
                    f"🎯 CRYPTO {side} TARGET 1 HIT! | {sym}\n"
                    f"Entry: {fmt_price(trade['entry'])} -> Current: {fmt_price(ltp)} (+6%)\n"
                    f"✅ 50% Profit book karein aur SL ko Entry par trail karein!",
                    chat_ids
                )
            elif t2_hit:
                notify(
                    f"🏆 CRYPTO {side} TARGET 2 HIT! | {sym}\n"
                    f"Entry: {fmt_price(trade['entry'])} -> Exit: {fmt_price(ltp)} (+10%)\n"
                    f"💰 Poora profit book karein!",
                    chat_ids
                )
                closed.append(ticker)
            elif sl_hit:
                notify(
                    f"🛑 CRYPTO {side} STOP-LOSS HIT! | {sym}\n"
                    f"Entry: {fmt_price(trade['entry'])} -> Exit: {fmt_price(ltp)} (-3%)\n"
                    f"⚠️ Position exit karein.",
                    chat_ids
                )
                closed.append(ticker)
        except Exception:
            pass

    for ticker in closed:
        del trades[ticker]

def main():
    state = load_state()
    chat_ids = get_active_chat_ids()
    n = now_ist()
    today_str = n.strftime("%Y-%m-%d")
    now_ts = int(dt.datetime.now(dt.timezone.utc).timestamp())

    if not state["init"]:
        state["init"] = True
        notify(
            "🚀 JS MASTER CRYPTO & INDEX BOT LIVE (24x7)!\n"
            "✅ Global Crypto Index (BTC, ETH, SOL, BNB, XRP)\n"
            "✅ Confirmed BUY & SELL Breakout/Breakdown Signals\n"
            "✅ Live Breaking Crypto News & Whale Shock Detector",
            chat_ids
        )
        notify(get_crypto_index_summary(), chat_ids)

    check_breaking_crypto_news(state, chat_ids)

    if n.hour == 9 and 0 <= n.minute <= 20 and state["morning_date"] != today_str:
        state["morning_date"] = today_str
        notify("🌅 GOOD MORNING CRYPTO TRADER!\n\n" + get_crypto_index_summary(), chat_ids)

    if n.hour == 21 and 0 <= n.minute <= 20 and state["night_date"] != today_str:
        state["night_date"] = today_str
        active_list = ", ".join([f"{k.replace('-USD', '')}({v.get('side','BUY')})" for k, v in state["active_trades"].items()]) or "None"
        notify(
            "🌙 NIGHT CRYPTO MARKET UPDATE\n\n"
            + get_crypto_index_summary()
            + f"\n\n📌 Active Crypto Positions: {active_list}",
            chat_ids
        )

    track_crypto_trades(state, chat_ids)

    for ticker, category in COINS.items():
        last_alert = state["alerted_cooldown"].get(ticker, 0)
        if (now_ts - last_alert) < (6 * 3600) or ticker in state["active_trades"]:
            continue

        res = analyze_coin(ticker, category)
        if res:
            state["alerted_cooldown"][ticker] = now_ts
            state["active_trades"][ticker] = {
                "side": res["side"],
                "entry": res["price"],
                "sl": res["sl"],
                "t1": res["t1"],
                "t2": res["t2"],
                "t1_hit": False
            }

            side_icon = "🟢 CONFIRMED BUY (LONG)" if res["side"] == "BUY" else "🔴 CONFIRMED SELL (SHORT)"
            msg = (
                f"{side_icon}\n"
                f"⚡ Trigger: {res['trigger']}\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🪙 Coin: {res['symbol']} ({res['category']})\n"
                f"📍 ENTRY: {fmt_price(res['price'])} (~₹{res['inr_price']:,}) [1h: {res['chg_1h']:+.2f}% | 24h: {res['chg_24h']:+.2f}%]\n"
                f"🛑 STOP-LOSS: {fmt_price(res['sl'])} (3%)\n"
                f"🎯 TARGET 1: {fmt_price(res['t1'])} (6%)\n"
                f"🏆 TARGET 2: {fmt_price(res['t2'])} (10%)\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📋 COIN A-TO-Z TECHNICAL DATA:\n"
                f"• EMA Levels: 20E {fmt_price(res['ema20'])} | 50E {fmt_price(res['ema50'])} | 200E {fmt_price(res['ema200'])}\n"
                f"• RSI (14): {res['rsi']}\n"
                f"• Volume Spike: {res['vol_ratio']}x (20-Hour Avg se zyada)\n"
                f"• 14D High/Low: {fmt_price(res['high_14d'])} / {fmt_price(res['low_14d'])}\n"
                f"• Support: {fmt_price(res['support'])} | Resistance: {fmt_price(res['resistance'])}"
            )
            notify(msg, chat_ids)

    save_state(state)

if __name__ == "__main__":
    main()
