import json
import time
import statistics
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

COINS = ["BTC", "ETH", "SOL"]
FILE = Path("paper_state.json")
FEE = 0.001
SLIPPAGE = 0.0005

def ema(values, period):
    result = statistics.mean(values[:period])
    for value in values[period:]:
        result += (value - result) * 2 / (period + 1)
    return result

def rsi(values, period=14):
    changes = [b-a for a,b in zip(values, values[1:])]
    gain = statistics.mean(max(x,0) for x in changes[:period])
    loss = statistics.mean(max(-x,0) for x in changes[:period])
    for x in changes[period:]:
        gain = (gain*(period-1)+max(x,0))/period
        loss = (loss*(period-1)+max(-x,0))/period
    if loss == 0:
        return 100 if gain else 50
    return 100-100/(1+gain/loss)

def market(coin):
    url = (
        "https://api.exchange.coinbase.com/products/"
        + coin + "-USD/candles?granularity=3600"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent":"PaperBot"}
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        rows = json.load(response)

    groups = {}
    for row in sorted(rows):
        bucket = int(row[0])//14400*14400
        if bucket+14400 <= time.time():
            groups.setdefault(bucket, []).append(row)

    candles = []
    for stamp, rows in sorted(groups.items()):
        if len(rows) == 4:
            candles.append((
                stamp,
                rows[-1][4],
                sum(r[5] for r in rows),
                max(r[2] for r in rows),
                min(r[1] for r in rows)
            ))

    if len(candles) < 60:
        raise ValueError("Insufficient candles")

    prices = [c[1] for c in candles]
    volumes = [c[2] for c in candles]
    price = prices[-1]
    ranges = [
        max(c[3]-c[4],
            abs(c[3]-p[1]),
            abs(c[4]-p[1]))
        for p,c in zip(candles,candles[1:])
    ]
    return {
        "stamp": candles[-1][0],
        "price": price,
        "fast": ema(prices,20),
        "slow": ema(prices,50),
        "rsi": rsi(prices),
        "volume": volumes[-1] /
            max(statistics.mean(volumes[-21:-1]),1e-9),
        "atr": statistics.mean(ranges[-14:]),
        "momentum": price/prices[-4]-1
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

markets = {coin: market(coin) for coin in COINS}
now = datetime.now(timezone.utc).isoformat()

for name, bot in state.items():
    print("\nBOT:", name)

    for coin, m in markets.items():
        price = m["price"]
        positions = bot["positions"]

        if bot["last"].get(coin) == m["stamp"]:
            continue

        bot["last"][coin] = m["stamp"]

        bullish = (
            price > m["fast"] > m["slow"]
        )

        if name == "Technical":
            entry = (
                bullish
                and 50 < m["rsi"] < 70
                and m["volume"] > 1.2
            )
            stop_pct = 0.03
        else:
            entry = (
                bullish
                and 45 < m["rsi"] < 75
                and m["momentum"] > 0
                and m["volume"] > 1.0
            )
            stop_pct = max(
                0.02,
                min(0.08, 2*m["atr"]/price)
            )

        if coin in positions:
            pos = positions[coin]

            if (
                price <= pos["stop"]
                or price >= pos["target"]
                or price < m["slow"]
            ):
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

        elif entry:
            equity = bot["cash"] + sum(
                p["qty"]*markets[c]["price"]
                for c,p in positions.items()
            )

            budget = min(
                bot["cash"],
                equity*0.25,
                equity*0.01/stop_pct
            )

            if budget >= 25:
                fill = price*(1+SLIPPAGE)
                qty = budget/(fill*(1+FEE))

                positions[coin] = {
                    "qty": qty,
                    "cost": budget,
                    "entry": fill,
                    "stop": fill*(1-stop_pct),
                    "target": fill*(1+2*stop_pct)
                }

                bot["cash"] -= budget

                bot["trades"].append({
                    "time": now,
                    "coin": coin,
                    "side": "BUY",
                    "price": fill,
                    "cost": budget
                })

                print(coin, "BUY", round(budget,2))

        print(
            coin,
            "Price:", round(price,2),
            "RSI:", round(m["rsi"],2),
            "Signal:", "BUY WATCH" if entry else "WAIT"
        )

    equity = bot["cash"] + sum(
        p["qty"]*markets[c]["price"]
        for c,p in bot["positions"].items()
    )

    bot["peak"] = max(bot["peak"],equity)
    drawdown = 100*(1-equity/bot["peak"])
    bot["drawdown"] = max(bot["drawdown"],drawdown)

    closed = [
        t for t in bot["trades"]
        if t["side"] == "SELL"
    ]

    wins = sum(t["pnl"] > 0 for t in closed)
    winrate = 100*wins/len(closed) if closed else 0

    print("Cash:", round(bot["cash"],2))
    print("Equity:", round(equity,2))
    print("Return %:", round((equity/1000-1)*100,2))
    print("Closed trades:", len(closed))
    print("Win rate %:", round(winrate,2))
    print("Max drawdown %:", round(bot["drawdown"],2))
    print("Open positions:", list(bot["positions"]))

FILE.write_text(json.dumps(state,indent=2))
print("\nPaper trading complete. No real orders.")
