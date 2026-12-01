 import urllib.request
import json
import statistics
import time

balance = 1000.00

def ema(prices, period):
    value = sum(prices[:period]) / period
    multiplier = 2 / (period + 1)
    for price in prices[period:]:
        value = price * multiplier + value * (1 - multiplier)
    return value

def rsi(prices, period=14):
    changes = [prices[i] - prices[i-1]
               for i in range(1, len(prices))]
    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]
    gain = sum(gains[:period]) / period
    loss = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        gain = (gain * (period-1) + g) / period
        loss = (loss * (period-1) + l) / period
    if loss == 0:
        return 100 if gain > 0 else 50
    return 100 - 100 / (1 + gain / loss)

print("CRYPTO PAPER TRADING BOT")
print(f"Starting balance: ${balance:.2f}")
print("MODE: ANALYSIS ONLY - NO REAL TRADES")

for coin in ["BTC", "ETH", "SOL"]:
    try:
        url = (
            "https://api.exchange.coinbase.com/products/"
            + coin + "-USD/candles?granularity=3600"
        )
        request = urllib.request.Request(
            url, headers={"User-Agent": "PaperTradingBot"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)

        groups = {}
        now = time.time()

        for candle in sorted(data):
            bucket = int(candle[0]) // 14400 * 14400
            if bucket + 14400 <= now:
                groups.setdefault(bucket, []).append(candle)

        candles = []
        for bucket, rows in sorted(groups.items()):
            if len(rows) == 4:
                candles.append([
                    bucket,
                    rows[-1][4],
                    sum(row[5] for row in rows)
                ])

        if len(candles) < 60:
            raise ValueError("Insufficient candle history")

        prices = [c[1] for c in candles]
        volumes = [c[2] for c in candles]

        price = prices[-1]
        fast = ema(prices, 20)
        slow = ema(prices, 50)
        strength = rsi(prices)
        average_volume = statistics.mean(volumes[-21:-1])
        volume_ratio = volumes[-1] / average_volume

        signal = "WAIT"

        if price > fast > slow and 50 < strength < 70:
            if volume_ratio > 1.2:
                signal = "BULLISH WATCH"

        if price < fast < slow and 30 < strength < 50:
            if volume_ratio > 1.2:
                signal = "BEARISH WATCH"

        print("\n" + "=" * 35)
        print(f"COIN: {coin}")
        print(f"4H closing price: ${price:,.2f}")
        print(f"RSI: {strength:.2f}")
        print(f"EMA 20: ${fast:,.2f}")
        print(f"EMA 50: ${slow:,.2f}")
        print(f"Volume ratio: {volume_ratio:.2f}x")
        print(f"SIGNAL: {signal}")

    except Exception as error:
        print(f"{coin} ERROR: {error}")

print("\nAnalysis complete.")
print("No real or simulated orders placed.")
