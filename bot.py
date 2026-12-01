import urllib.request
import json

balance = 1000.00

print("Crypto Paper Trading Bot")
print("Mode: PAPER TRADING")
print(f"Starting balance: ${balance:.2f}")
print("No real money will be traded.")

url = "https://api.coinbase.com/v2/prices/"

for coin in ["BTC", "ETH", "SOL"]:
    try:
        request = urllib.request.Request(
            url + coin + "-USD/spot",
            headers={"User-Agent": "PaperTradingBot"}
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.load(response)
            price = float(data["data"]["amount"])
            print(f"{coin}: ${price:,.2f}")
    except Exception as error:
        print(f"{coin} price unavailable: {error}")
