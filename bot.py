import json
import time
import statistics
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

BASE = "https://api.exchange.coinbase.com"
FILE = Path("paper_state.json")

MAX_COINS = 50
MAX_POSITIONS = 4
MIN_VOLUME = 1000000
RISK = 0.01
FEE = 0.001
SLIPPAGE = 0.0005

EXCLUDE = {
    "USDT", "USDC", "DAI", "USDS",
    "PYUSD", "EURC", "TUSD", "FDUSD",
    "GUSD", "USDP", "USD", "EUR",
    "GBP", "PAX", "WBTC", "CBBTC",
    "CBETH", "WETH", "RLUSD", "USD1",
    "USDE", "SUSDE"
}

def api(path):
    for attempt in range(3):
        try:
            time.sleep(0.15)
            req = urllib.request.Request(
                BASE + path,
                headers={"User-Agent": "PaperBotV2"}
            )
            with urllib.request.urlopen(
                req, timeout=15
            ) as response:
                return json.load(response)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)

def discover():
    products = api("/products")
    stats = api("/products/stats")
    ranked = []

    for p in products:
        coin = p["base_currency"]
        pair = p["id"]

        if (
            p["quote_currency"] != "USD"
            or coin in EXCLUDE
            or p.get("status") != "online"
            or p.get("trading_disabled")
            or p.get("cancel_only")
            or p.get("post_only")
            or p.get("limit_only")
        ):
            continue

        try:
            s = stats[pair].get("stats_24hour", stats[pair])
            turnover = (
                float(s["volume"]) *
                float(s["last"])
            )

            if turnover >= MIN_VOLUME:
                ranked.append((turnover, coin))
        except (KeyError, ValueError, TypeError):
            continue

    ranked.sort(reverse=True)
    return [coin for _, coin in ranked[:MAX_COINS]]

def ema(values, period):
    result = statistics.mean(values[:period])
    for value in values[period:]:
        result += (
            value - result
        ) * 2 / (period + 1)
    return result

def rsi(values, period=14):
    changes = [
        b-a for a,b in zip(values, values[1:])
    ]

    gain = statistics.mean(
        max(x,0) for x in changes[:period]
    )
    loss = statistics.mean(
        max(-x,0) for x in changes[:period]
    )

    for x in changes[period:]:
        gain = (gain*(period-1)+max(x,0))/period
        loss = (loss*(period-1)+max(-x,0))/period

    if loss == 0:
        return 100 if gain else 50

    return 100-100/(1+gain/loss)

def market(coin):
    rows = api(
        "/products/" + coin +
        "-USD/candles?granularity=3600"
    )

    groups = {}
    cutoff = int(time.time())//14400*14400

    for row in sorted(rows):
        bucket = int(row[0])//14400*14400
        if bucket < cutoff:
            groups.setdefault(bucket, []).append(row)

    candles = []

    for stamp, rows in sorted(groups.items()):
        expected = {
            stamp + i*3600 for i in range(4)
        }

        if {int(r[0]) for r in rows} == expected:
            candles.append((
                stamp,
                rows[-1][4],
                sum(r[5] for r in rows),
                max(r[2] for r in rows),
                min(r[1] for r in rows)
            ))

    if len(candles) < 60:
        raise ValueError("Insufficient candles")

    if candles[-1][0] != cutoff-14400:
        raise ValueError("Stale market data")

    prices = [c[1] for c in candles]
    volumes = [c[2] for c in candles]
    price = prices[-1]

    ranges = [
        max(
            c[3]-c[4],
            abs(c[3]-p[1]),
            abs(c[4]-p[1])
        )
        for p,c in zip(candles,candles[1:])
    ]

    fast = ema(prices,20)
    slow = ema(prices,50)

    return {
        "stamp": candles[-1][0],
        "price": price,
        "fast": fast,
        "slow": slow,
        "rsi": rsi(prices),
        "volume": volumes[-1] / max(
            statistics.mean(volumes[-21:-1]),
            1e-9
        ),
        "atr": statistics.mean(ranges[-14:]),
        "momentum": price/prices[-4]-1,
        "trend": fast/slow-1
    }

def new_account():
    return {
        "cash": 1000.0,
        "positions": {},
        "trades": [],
        "last": {},
        "peak": 1000.0,
        "drawdown": 0.0
    }

if FILE.exists():
    state = json.loads(FILE.read_text())
else:
    state = {
        "Technical": new_account(),
        "Adaptive": new_account()
    }

held = {
    coin
    for bot in state.values()
    for coin in bot["positions"]
}

universe = discover()

if not universe:
    raise RuntimeError("No eligible trading pairs")

coins = sorted(set(universe) | held | {"BTC"})
markets = {}

for coin in coins:
    try:
        markets[coin] = market(coin)
    except Exception as error:
        print(coin, "DATA ERROR:", error)

if "BTC" not in markets:
    raise RuntimeError("BTC data unavailable")

missing = held - set(markets)

if missing:
    raise RuntimeError(
        "Missing held asset data: " + str(missing)
    )

btc = markets["BTC"]

if btc["price"] > btc["fast"] > btc["slow"]:
    regime = "BULLISH"
elif btc["price"] < btc["fast"] < btc["slow"]:
    regime = "BEARISH"
else:
    regime = "SIDEWAYS"

print("PAPER TRADING V2")
print("Eligible tokens:", len(universe))
print("Markets loaded:", len(markets))
print("Market regime:", regime)
print("Watchlist:", ", ".join(universe))

now = datetime.now(timezone.utc).isoformat()

def equity(bot):
    return bot["cash"] + sum(
        p["qty"] * markets[c]["price"]
        for c,p in bot["positions"].items()
    )

def opportunity(name, m):
    bullish = (
        m["price"] > m["fast"] > m["slow"]
    )

    if name == "Technical":
        valid = (
            bullish
            and 50 < m["rsi"] < 70
            and m["volume"] > 1.2
        )

        stop = 0.03

        score = (
            m["trend"]*100
            + min(m["volume"],4)*2
            + m["momentum"]*100
        )

    else:
        stop = max(
            0.02,
            min(0.08, 2*m["atr"]/m["price"])
        )

        if regime == "BULLISH":
            valid = (
                bullish
                and 45 < m["rsi"] < 75
                and m["volume"] > 1.0
                and m["momentum"] > 0
            )

        elif regime == "SIDEWAYS":
            valid = (
                bullish
                and 50 < m["rsi"] < 68
                and m["volume"] > 1.5
                and m["momentum"] > 0.02
            )

        else:
            valid = False

        score = (
            m["trend"]*100
            + m["momentum"]*150
            + min(m["volume"],4)*2
            - stop*100
        )

    return valid, score, stop

for name, bot in state.items():
    print("\nBOT:", name)
    positions = bot["positions"]
    candidates = []
    processed = []

    for coin, m in markets.items():
        if bot["last"].get(coin) == m["stamp"]:
            continue

        processed.append(coin)
        price = m["price"]

        if coin in positions:
            pos = positions[coin]

            exit_trade = (
                price <= pos["stop"]
                or price >= pos["target"]
                or price < m["slow"]
            )

            if exit_trade:
                fill = price*(1-SLIPPAGE)
                proceeds = pos["qty"]*fill*(1-FEE)
                pnl = proceeds-pos["cost"]

                bot["cash"] += proceeds

                bot["trades"].append({
                    "time": now,
                    "coin": coin,
                    "side": "SELL",
                    "price": fill,
                    "pnl": pnl
                })

                del positions[coin]
                print(coin, "SELL", round(pnl,2))

            continue

        if coin not in universe:
            continue

        valid, score, stop = opportunity(name,m)

        if valid:
            candidates.append((score,coin,stop))

    candidates.sort(reverse=True)

    print("Qualified setups:", len(candidates))

    for score, coin, stop in candidates[:10]:
        print(
            "RANKED:", coin,
            "Score:", round(score,2)
        )

    for score, coin, stop in candidates:
        if len(positions) >= MAX_POSITIONS:
            break

        if coin in positions:
            continue

        value = equity(bot)

        risk_distance = (
            stop + 2*FEE + 2*SLIPPAGE
        )

        budget = min(
            bot["cash"],
            value*0.25,
            value*RISK/risk_distance
        )

        if budget < 25:
            continue

        fill = markets[coin]["price"]*(1+SLIPPAGE)
        qty = budget/(fill*(1+FEE))

        positions[coin] = {
            "qty": qty,
            "cost": budget,
            "entry": fill,
            "stop": fill*(1-stop),
            "target": fill*(1+2*stop)
        }

        bot["cash"] -= budget

        bot["trades"].append({
            "time": now,
            "coin": coin,
            "side": "BUY",
            "price": fill,
            "cost": budget
        })

        print(
            coin, "BUY",
            "Amount:", round(budget,2),
            "Stop:", round(fill*(1-stop),6),
            "Target:", round(fill*(1+2*stop),6)
        )

    for coin in processed:
        bot["last"][coin] = markets[coin]["stamp"]

    value = equity(bot)

    bot["peak"] = max(bot["peak"],value)

    drawdown = 100*(1-value/bot["peak"])

    bot["drawdown"] = max(
        bot["drawdown"],drawdown
    )

    closed = [
        t for t in bot["trades"]
        if t["side"] == "SELL"
    ]

    wins = sum(t["pnl"] > 0 for t in closed)
    losses = sum(t["pnl"] < 0 for t in closed)

    winrate = (
        100*wins/len(closed) if closed else 0
    )

    print("Cash:", round(bot["cash"],2))
    print("Equity:", round(value,2))
    print("Return %:", round((value/1000-1)*100,2))
    print("Closed trades:", len(closed))
    print("Wins:", wins)
    print("Losses:", losses)
    print("Win rate %:", round(winrate,2))
    print("Max drawdown %:", round(bot["drawdown"],2))
    print("Open positions:", list(positions))

temp = FILE.with_suffix(".tmp")
temp.write_text(json.dumps(state,indent=2))
temp.replace(FILE)

print("\nPaper trading complete.")
print("No real orders placed.")
