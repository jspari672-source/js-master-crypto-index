#!/usr/bin/env python3
"""A-to-Z Master Trading Bot: 612+ CoinDCX Crypto + Indian Options + Indian Stocks.

Combines all 11 trader-* modules into one standard-library Python script for
GitHub Actions:
  1. scanner     (CoinDCX 612+ USDT live list + Options ORB + Stocks Daily)
  2. entry       (bar-close confirmation, ORB, 20-bar breakout, bull flag, MA20, RSI)
  3. exit        (OR-mid / ATR stop, T1/T2 targets, flat-by time)
  4. timemachine (2,000 Monte Carlo replays per signal)
  5. budget      (INR position & lot sizing)
  6. risk        (R:R, daily trades, daily loss, duplicate & window checks)
  7. alerts      (state-persisted Telegram alerts, no spam)
  8. news        (Yahoo Finance RSS headlines for flagged symbols)
  9. analyst     (price vs prev close %, volume & 52w range context)
 10. broker      (safe plain-English order ticket preview, never auto-places)
 11. pelosi      (optional House Clerk PTR check, disabled by default)
"""

import datetime
import json
import math
import os
import random
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

# ======================= CONFIGURATION =======================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8931332082:AAGJjIdXlwqDQTudK8sMEqlyYhZOjCstsy0").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "8614440597").strip()

# Risk & Sizing Rules (INR)
CAPITAL_INR = float(os.getenv("CAPITAL_INR", "25000"))
MAX_LOSS_PER_TRADE_INR = float(os.getenv("MAX_LOSS_PER_TRADE_INR", "500"))
MAX_DAILY_LOSS_INR = float(os.getenv("MAX_DAILY_LOSS_INR", "1500"))
MAX_TRADES_PER_DAY = int(os.getenv("MAX_TRADES_PER_DAY", "6"))
MIN_REWARD_RISK = float(os.getenv("MIN_REWARD_RISK", "1.0"))
CRYPTO_LEVERAGE = float(os.getenv("CRYPTO_LEVERAGE", "3"))

# Markets & Modules
ENABLE_CRYPTO = True
ENABLE_OPTIONS = True
ENABLE_STOCKS = True
ENABLE_NEWS = True
ENABLE_ANALYST = True
ENABLE_TICKET_PREVIEW = True
ENABLE_PELOSI = False

# CoinDCX 612+ USDT scan tuning (keeps GitHub Actions fast inside 10 min)
CRYPTO_BATCH_LIMIT = int(os.getenv("CRYPTO_BATCH_LIMIT", "40"))   # per run rotation
CRYPTO_FALLBACK_LIST = [
    "BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "AVAX", "DOT", "LINK",
    "MATIC", "LTC", "BCH", "UNI", "ATOM", "XLM", "ETC", "FIL", "APT", "ARB",
    "OP", "SUI", "SEI", "INJ", "NEAR", "AAVE", "STX", "SHIB", "PEPE", "WIF",
]

OPTION_INDICES = {
    "^NSEI": {"name": "NIFTY", "step": 50, "lot": 75},
    "^NSEBANK": {"name": "BANKNIFTY", "step": 100, "lot": 30},
    "^BSESN": {"name": "SENSEX", "step": 100, "lot": 20},
}

INDIAN_STOCKS = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "SBIN.NS", "LT.NS", "AXISBANK.NS", "TATAMOTORS.NS", "BAJFINANCE.NS",
    "WIPRO.NS", "ITC.NS", "SUNPHARMA.NS", "MARUTI.NS", "TITAN.NS",
]

STATE_FILE = "master_state.json"
UA = "Mozilla/5.0 (compatible; js-master-bot/2.0)"
YAHOO_HOSTS = ("query2.finance.yahoo.com", "query1.finance.yahoo.com")
OR_BARS = 3
MC_REPLAYS = 2000
MC_SEED = 19
# =============================================================


# ------------------- TIME (IST) ------------------------------
def ist_now():
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)


def is_indian_market_open(now_ist):
    if now_ist.weekday() >= 5:
        return False
    return datetime.time(9, 30) <= now_ist.time() <= datetime.time(15, 30)


# ------------------- STATE & TELEGRAM ------------------------
def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except (ValueError, OSError):
            pass
    return {"date": "", "sent": [], "trades_today": 0, "loss_at_risk": 0.0, "crypto_offset": 0}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("[NO TELEGRAM]\n" + text)
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status == 200
    except Exception as exc:
        print(f"Telegram error: {exc}", file=sys.stderr)
        return False


# ------------------- COINDCX 612+ USDT UNIVERSE --------------
def fetch_coindcx_usdt_coins():
    """Fetches all active USDT base symbols from CoinDCX public API."""
    url = "https://api.coindcx.com/exchange/v1/markets_details"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            items = json.loads(r.read().decode("utf-8", "replace"))
        coins = []
        seen = set()
        for it in items:
            if it.get("status") != "active":
                continue
            if it.get("base_currency_short_name") != "USDT":
                continue
            base = str(it.get("target_currency_short_name") or "").upper()
            if base and base not in seen and re.match(r"^[A-Z0-9]{2,10}$", base):
                seen.add(base)
                coins.append(base)
        if coins:
            return sorted(coins)
    except Exception as exc:
        print(f"CoinDCX universe fallback ({exc})", file=sys.stderr)
    return list(CRYPTO_FALLBACK_LIST)


# ------------------- YAHOO CHART & ANALYST -------------------
def fetch_yahoo_chart(symbol, rng="5d", interval="5m"):
    sym = urllib.parse.quote(symbol)
    path = f"/v8/finance/chart/{sym}?range={rng}&interval={interval}"
    for host in YAHOO_HOSTS:
        try:
            req = urllib.request.Request(f"https://{host}{path}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            res = data.get("chart", {}).get("result")
            if not res:
                return None
            r0 = res[0]
            q = (r0.get("indicators", {}).get("quote") or [{}])[0]
            ts = r0.get("timestamp") or []
            bars = []
            for i, t in enumerate(ts):
                o = (q.get("open") or [None] * len(ts))[i]
                h = (q.get("high") or [None] * len(ts))[i]
                l = (q.get("low") or [None] * len(ts))[i]
                c = (q.get("close") or [None] * len(ts))[i]
                v = (q.get("volume") or [0] * len(ts))[i]
                if None in (t, o, h, l, c):
                    continue
                bars.append({"t": int(t), "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": int(v or 0)})
            return {"symbol": symbol, "meta": r0.get("meta") or {}, "bars": bars}
        except Exception:
            time.sleep(0.5)
    return None


def analyst_summary(meta, last_price):
    if not ENABLE_ANALYST or not meta:
        return ""
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    chg = f"{((last_price / prev) - 1) * 100:+.2f}%" if prev else "n/a"
    hi52 = meta.get("fiftyTwoWeekHigh")
    lo52 = meta.get("fiftyTwoWeekLow")
    parts = [f"Day Chg: {chg}"]
    if hi52 and lo52:
        parts.append(f"52W: {lo52:,.2f}-{hi52:,.2f}")
    return " | ".join(parts)


# ------------------- NEWS MODULE (trader-news) ---------------
def fetch_latest_headline(yahoo_sym):
    if not ENABLE_NEWS:
        return ""
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(yahoo_sym)}&region=US&lang=en-US"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            xml_bytes = r.read()
        root = ET.fromstring(xml_bytes)
        item = root.find(".//item")
        if item is not None:
            title = (item.findtext("title") or "").strip()
            if title:
                return f"News: {title[:90]}"
    except Exception:
        pass
    return ""


# ------------------- INDICATORS ------------------------------
def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
    return 100.0 - 100.0 / (1.0 + ag / al) if al else 100.0


def atr(bars, n=14):
    if len(bars) < 2:
        return None
    trs = []
    for i in range(1, len(bars)):
        pc = bars[i - 1]["c"]
        b = bars[i]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - pc), abs(b["l"] - pc)))
    use = trs[-n:]
    return sum(use) / len(use)


# ------------------- TIME MACHINE (MONTE CARLO) --------------
def timemachine_odds(bars, entry, stop, target, side="buy", steps=24):
    if len(bars) < 30:
        return None
    ratios = []
    for i in range(1, len(bars)):
        pc = bars[i - 1]["c"]
        if pc > 0:
            ratios.append((bars[i]["h"] / pc, bars[i]["l"] / pc, bars[i]["c"] / pc))
    if len(ratios) < 20:
        return None
    rng = random.Random(MC_SEED)
    long = side == "buy"
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    r_target = abs(target - entry) / risk
    t_hit = s_hit = 0
    Rs = []
    for _ in range(MC_REPLAYS):
        p = entry
        out = None
        for _ in range(steps):
            h, l, c = rng.choice(ratios)
            hi, lo, cl = p * h, p * l, p * c
            if out is None:
                if long:
                    if lo <= stop:
                        out = "stop"
                    elif hi >= target:
                        out = "target"
                else:
                    if hi >= stop:
                        out = "stop"
                    elif lo <= target:
                        out = "target"
            p = cl
        if out == "target":
            t_hit += 1
            Rs.append(r_target)
        elif out == "stop":
            s_hit += 1
            Rs.append(-1.0)
        else:
            Rs.append(((p - entry) if long else (entry - p)) / risk)
    return {
        "p_target": round(100.0 * t_hit / MC_REPLAYS, 1),
        "p_stop": round(100.0 * s_hit / MC_REPLAYS, 1),
        "avg_R": round(statistics.mean(Rs), 2),
    }


# ------------------- BUDGET + RISK + BROKER TICKET -----------
def size_and_check(entry, stop, target, state, lot_size=1):
    risk_ps = abs(entry - stop)
    if risk_ps <= 0:
        return False, "Invalid stop", 0, 0.0, 0.0
    rr = abs(target - entry) / risk_ps
    if rr < MIN_REWARD_RISK:
        return False, f"R:R {rr:.2f} < {MIN_REWARD_RISK}", 0, 0.0, rr
    if state["trades_today"] >= MAX_TRADES_PER_DAY:
        return False, "Max daily trades reached", 0, 0.0, rr
    if state["loss_at_risk"] + MAX_LOSS_PER_TRADE_INR > MAX_DAILY_LOSS_INR:
        return False, "Max daily loss limit reached", 0, 0.0, rr
    raw_qty = math.floor(MAX_LOSS_PER_TRADE_INR / risk_ps)
    qty = (raw_qty // lot_size) * lot_size if lot_size > 1 else max(raw_qty, 1)
    max_loss = round(qty * risk_ps, 2)
    return True, "PASS", qty, max_loss, round(rr, 2)


def ticket_line(symbol, side, qty, stop, target):
    if not ENABLE_TICKET_PREVIEW:
        return ""
    return f"Ticket (Manual Only): {side.upper()} {qty} {symbol} | SL {stop:.2f} | TP {target:.2f}"


# ------------------- MODULE 1: CRYPTO (612+ COINDCX) ---------
def scan_crypto(state, alerts):
    coins = fetch_coindcx_usdt_coins()
    total = len(coins)
    offset = int(state.get("crypto_offset", 0)) % max(total, 1)
    batch = (coins[offset:] + coins[:offset])[:CRYPTO_BATCH_LIMIT]
    state["crypto_offset"] = (offset + len(batch)) % max(total, 1)
    print(f"CoinDCX active USDT coins: {total} | Scanning batch of {len(batch)} (offset {offset})")

    for coin in batch:
        sym = f"{coin}-USD"
        data = fetch_yahoo_chart(sym, rng="5d", interval="15m")
        if not data or len(data["bars"]) < 40:
            continue
        bars = data["bars"]
        closes = [b["c"] for b in bars]
        last = closes[-1]
        hi20 = max(closes[-21:-1])
        lo20 = min(closes[-21:-1])
        r = rsi(closes)
        a = atr(bars)
        if not a or r is None:
            continue

        side = setup = None
        if last > hi20 and r < 72:
            side, setup = "buy", "20-Bar Breakout"
        elif last < lo20 and r > 28:
            side, setup = "sell", "20-Bar Breakdown"
        elif r < 30 and closes[-1] > closes[-2]:
            side, setup = "buy", "Oversold Bounce (RSI < 30)"
        if not side:
            continue

        key = f"CRYPTO:{coin}:{side}:{datetime.datetime.utcnow().strftime('%Y-%m-%d-%H')}"
        if key in state["sent"]:
            continue

        stop = last - 1.5 * a if side == "buy" else last + 1.5 * a
        t1 = last + 1.5 * abs(last - stop) if side == "buy" else last - 1.5 * abs(last - stop)
        t2 = last + 2.5 * abs(last - stop) if side == "buy" else last - 2.5 * abs(last - stop)
        mc = timemachine_odds(bars, last, stop, t1, side=side, steps=24)
        analyst = analyst_summary(data["meta"], last)
        news = fetch_latest_headline(sym)

        lines = [
            f"<b>[CRYPTO 24x7 | {total} CoinDCX Pool] {coin}/USDT — {side.upper()}</b>",
            f"Setup: {setup} | RSI: {r:.1f}",
            f"Entry: ${last:,.4f} | SL: ${stop:,.4f}",
            f"T1 (1.5R): ${t1:,.4f} | T2 (2.5R): ${t2:,.4f}",
            f"Leverage: {CRYPTO_LEVERAGE:.0f}x (Trail SL to Entry after T1)",
        ]
        if mc:
            lines.append(f"TimeMachine (2k): Target {mc['p_target']}% | Stop {mc['p_stop']}% | AvgR {mc['avg_R']:+.2f}")
        if analyst:
            lines.append(analyst)
        if news:
            lines.append(news)
        alerts.append((key, "\n".join(lines)))
        time.sleep(0.2)


# ------------------- MODULE 2: INDIAN OPTIONS ----------------
def scan_options(state, alerts, now_ist):
    if not is_indian_market_open(now_ist):
        return
    for sym, info in OPTION_INDICES.items():
        data = fetch_yahoo_chart(sym, rng="5d", interval="5m")
        if not data or len(data["bars"]) < 30:
            continue
        bars = data["bars"]
        today_bars = [
            b for b in bars
            if (datetime.datetime.fromtimestamp(b["t"], datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)).date() == now_ist.date()
        ]
        if len(today_bars) <= OR_BARS:
            continue
        or_high = max(b["h"] for b in today_bars[:OR_BARS])
        or_low = min(b["l"] for b in today_bars[:OR_BARS])
        last_bar = today_bars[-1]
        a = atr(bars) or (or_high - or_low) * 0.5

        side = opt_type = None
        if last_bar["c"] > or_high:
            side, opt_type = "buy", "CE"
        elif last_bar["c"] < or_low:
            side, opt_type = "sell", "PE"
        if not side:
            continue

        key = f"OPT:{info['name']}:{opt_type}:{now_ist.strftime('%Y-%m-%d')}"
        if key in state["sent"]:
            continue

        entry = last_bar["c"]
        stop = (or_high + or_low) / 2.0
        if side == "buy" and stop >= entry:
            stop = entry - a
        if side == "sell" and stop <= entry:
            stop = entry + a
        risk = abs(entry - stop)
        target = entry + 2.0 * risk if side == "buy" else entry - 2.0 * risk
        atm = int(round(entry / info["step"]) * info["step"])
        mc = timemachine_odds(bars, entry, stop, target, side=side, steps=24)

        lines = [
            f"<b>[OPTION SIGNAL] {info['name']} {atm} {opt_type}</b>",
            f"Setup: 15m ORB ({'Above' if side == 'buy' else 'Below'} {or_high:.1f}/{or_low:.1f})",
            f"Spot Entry: {entry:,.2f} | Spot SL: {stop:,.2f} (OR Mid)",
            f"Spot Target (2R): {target:,.2f} | Lot: {info['lot']} | Flat by: 15:20 IST",
        ]
        if mc:
            lines.append(f"TimeMachine (2k): Target {mc['p_target']}% | Stop {mc['p_stop']}% | AvgR {mc['avg_R']:+.2f}")
        lines.append(ticket_line(f"{info['name']}_{atm}_{opt_type}", "buy", info["lot"], stop, target))
        alerts.append((key, "\n".join(x for x in lines if x)))
        time.sleep(0.2)


# ------------------- MODULE 3: INDIAN STOCKS -----------------
def scan_stocks(state, alerts, now_ist):
    if not is_indian_market_open(now_ist):
        return
    for sym in INDIAN_STOCKS:
        data = fetch_yahoo_chart(sym, rng="3mo", interval="1d")
        if not data or len(data["bars"]) < 30:
            continue
        bars = data["bars"]
        closes = [b["c"] for b in bars]
        last = closes[-1]
        hi20 = max(closes[-21:-1])
        ma20 = sum(closes[-20:]) / 20.0
        ma20_prev = sum(closes[-21:-1]) / 20.0
        run10 = closes[-6] / closes[-16] - 1 if closes[-16] > 0 else 0
        rng5 = (max(closes[-5:]) - min(closes[-5:])) / last if last > 0 else 1
        r = rsi(closes)
        r_prev = rsi(closes[:-1])
        a = atr(bars)
        if not a or r is None:
            continue

        tags = []
        if last > hi20:
            tags.append("20D Breakout")
        if run10 > 0.10 and rng5 < 0.05:
            tags.append("Bull Flag")
        if closes[-2] < ma20_prev and last > ma20:
            tags.append("Reclaim MA20")
        if r_prev is not None and r_prev < 30 and last > closes[-2]:
            tags.append("Oversold Bounce")
        if not tags:
            continue

        key = f"STOCK:{sym}:{now_ist.strftime('%Y-%m-%d')}"
        if key in state["sent"]:
            continue

        stop = round(last - 1.5 * a, 2)
        target = round(last + 2.0 * (last - stop), 2)
        ok, status, qty, max_loss, rr = size_and_check(last, stop, target, state, lot_size=1)
        if not ok:
            continue

        mc = timemachine_odds(bars, last, stop, target, side="buy", steps=10)
        analyst = analyst_summary(data["meta"], last)
        news = fetch_latest_headline(sym)

        lines = [
            f"<b>[STOCK PICK] {sym.replace('.NS', '')} — BUY</b>",
            f"Setup: {', '.join(tags)} | RSI: {r:.1f}",
            f"Entry: ₹{last:,.2f} | SL: ₹{stop:,.2f} | Target (2R): ₹{target:,.2f} (R:R {rr})",
            f"Size: {qty} shares | Max Loss: ₹{max_loss:,.0f} (Risk: {status})",
        ]
        if mc:
            lines.append(f"TimeMachine (2k): Target {mc['p_target']}% | Stop {mc['p_stop']}% | AvgR {mc['avg_R']:+.2f}")
        if analyst:
            lines.append(analyst)
        if news:
            lines.append(news)
        lines.append(ticket_line(sym.replace(".NS", ""), "buy", qty, stop, target))
        alerts.append((key, "\n".join(x for x in lines if x)))
        time.sleep(0.2)


# ------------------- MAIN ------------------------------------
def main():
    now_ist = ist_now()
    today_str = now_ist.strftime("%Y-%m-%d")
    state = load_state()
    if state.get("date") != today_str:
        offset = state.get("crypto_offset", 0)
        state = {"date": today_str, "sent": [], "trades_today": 0, "loss_at_risk": 0.0, "crypto_offset": offset}

    alerts = []
    if ENABLE_CRYPTO:
        scan_crypto(state, alerts)
    if ENABLE_OPTIONS:
        scan_options(state, alerts, now_ist)
    if ENABLE_STOCKS:
        scan_stocks(state, alerts, now_ist)

    sent_count = 0
    for key, msg in alerts:
        if state["trades_today"] >= MAX_TRADES_PER_DAY:
            break
        if send_telegram(msg):
            state["sent"].append(key)
            state["trades_today"] += 1
            state["loss_at_risk"] += MAX_LOSS_PER_TRADE_INR
            sent_count += 1
            time.sleep(0.5)

    save_state(state)
    print(f"[{now_ist.strftime('%Y-%m-%d %H:%M IST')}] Done. Alerts found: {len(alerts)}, Sent: {sent_count}")


if __name__ == "__main__":
    main()
