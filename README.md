# Polymarket Penny Picker

**This project is for educational and testing purposes only. It is experimental, not financial advice, and not a tool for making money.**

_There's a nice saying, "picking up pennies in front of a steamroller": many small wins, with the risk of a rare loss._

A simple bot for Polymarket's 5-minute crypto "Up or Down" markets (BTC, ETH, SOL).
It tests a popular idea: in the last 30 seconds, buy the side that is almost sure to win
(priced 0.90-0.99) and hold it to the end.

Read the [disclaimer](DISCLAIMER.md) before using real money.

العربية: [README.ar.md](README.ar.md)

## Results (December 2026)

| Test                                                   | Trades | Win rate | Avg price paid |                                Return |
| ------------------------------------------------------ | -----: | -------: | -------------: | ------------------------------------: |
| Backtest: last 120 s, price 0.82-0.98                  |  1,989 |    89.7% |          0.903 |                                -1.03% |
| Backtest: last 30 s, price 0.90-0.99 (this bot's rule) |    347 |    97.4% |          0.951 | +2.29% (+1.25% if filled 0.01 higher) |
| Paper trading on live order books (11.5 h)             |     57 |    93.0% |          0.955 |                                -2.85% |

- Backtest: 2,592 resolved markets from Nov 30 to Dec 3, 2026. One $50 trade per market,
  entered at the price of a real trade, with Polymarket's taker fees.
- To break even you must win more often than the price you pay (0.955 needs about 95.6% with fees).
  One loss wipes out about 20 wins.
- In about 85% of windows nobody was selling the leading side in the last 30 seconds,
  so the bot only trades in the remaining windows.

### Paper trading log (screenshots)

Start of the run, Dec 3, 2026 (06:13-10:09 UTC):

![Paper trading log, start of the run](pic1.png)

End of the run (13:28-17:49 UTC):

![Paper trading log, end of the run](pic2.png)

## How it works

1. Every 5 minutes it reads the public order book of each market. Both sides count, because
   a bid on Up is also an offer on Down.
2. In the last `ENTRY_WINDOW` seconds, if the leading side costs between `MIN_PRICE` and
   `MAX_PRICE`, it buys with a fill-and-kill order, never paying more than 0.01 above the price it saw.
3. It holds to the end, logs the result, and can claim winnings by itself (needs a Relayer API key).

## Quick start

**Dry run** (no wallet, no money; Python 3.8+, no packages):

```bash
cp config.env.example config.env
python3 live_bot.py
```

**Live** (real money; Python 3.11+):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# edit config.env: PRIVATE_KEY, WALLET_ADDRESS, optional RELAYER_API_KEY(_ADDRESS), then LIVE=yes
.venv/bin/python live_bot.py
```

On macOS you can double-click `setup.command` once, then `run_live.command`.
If macOS won't open them, run `bash setup.command` and `bash run_live.command` in Terminal instead.

The live order path uses the official SDK ([polymarket-client](https://github.com/Polymarket/py-sdk) 0.21)
and was tested offline only. Start with the minimum stake and watch it.

## Settings (`config.env`)

| Key                                 | Default         | Meaning                                          |
| ----------------------------------- | --------------- | ------------------------------------------------ |
| `LIVE`                              | `no`            | `yes` sends real orders                          |
| `STAKE_USD`                         | `5`             | dollars per trade (minimum 5)                    |
| `DAILY_LOSS_LIMIT_USD`              | `20`            | stop for the rest of the UTC day after this loss |
| `MAX_TRADES_PER_DAY`                | `150`           | daily cap                                        |
| `ASSETS`                            | `btc,eth,sol`   | markets to trade                                 |
| `MIN_PRICE` / `MAX_PRICE`           | `0.90` / `0.99` | price band for the leading side                  |
| `ENTRY_WINDOW` / `MIN_SECONDS_LEFT` | `30` / `3`      | when to buy (seconds before the end)             |

- Pause: create a file named `STOP` in the folder. Stop: `Ctrl+C`.
- Output: `live_summary.txt` (totals), `live_trades.csv` (every trade), `live_bot.log`.

## Safety

- Use a new wallet that holds only what you can afford to lose.
- `config.env` holds your private key. It is in `.gitignore`. Never commit or share it.
- Not affiliated with or endorsed by Polymarket. Check Polymarket's terms and the laws where you live.

## License

[MIT](LICENSE). Provided as is, without warranty.

## Support me

If this project helped you, you can support it here:

- **Bitcoin (BTC):** `bc1qzygngwzmvtm8ec3lufxn38p5le37yncst0ptme`
- **Ethereum (ETH):** `0xf657Bc52bb3eFC44276f521aa947229c92A22651`
- **USDT (TRON / TRC20):** `TSnDYLQnwF9uBwj1p9N1chL8EYbwgWjRhS`
- **PayPal:** https://www.paypal.com/ncp/payment/TMERR4EV3MGXG
- **Ko-fi:** https://ko-fi.com/makintoshz
