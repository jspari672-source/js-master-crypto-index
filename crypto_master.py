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
            res = requests.post(
                f"https://api.telegram.org/bot{CFG['telegram_token']}/sendMessage",
                data={"chat_id": cid, "text": msg},
                timeout=15,
            ).json()
            if not res.get("ok"):
                print("Telegram API Error:", res)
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
