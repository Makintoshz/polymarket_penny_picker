#!/usr/bin/env python3
"""
Polymarket Penny Picker - bot for 5-minute Up/Down markets (can send real orders).

In the last ENTRY_WINDOW seconds of every 5-minute window (BTC / ETH / SOL),
buy the leading side (Up or Down) if its price is between MIN_PRICE and
MAX_PRICE, hold to the end, collect $1 a share if it wins.

Safety:
  * LIVE=no in config.env (the default) = dry run: no orders, no key needed.
  * LIVE=yes sends real orders through the official Polymarket SDK.
  * Never pays more than 1 cent above the price it saw, and never above MAX_PRICE.
  * Stops for the rest of the UTC day after DAILY_LOSS_LIMIT_USD or MAX_TRADES_PER_DAY.
  * Put a file named STOP in this folder to pause new trades; delete it to resume.

Files it writes here:
  live_summary.txt   totals (open this one)
  live_trades.csv    every trade and its result
  live_pending.json  trades waiting for a result (internal)
"""

import csv
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
WINDOW = 300
WATCH_FROM = 120          # start reading order books this many seconds before the end
POLL_EVERY = 1.0
MAX_ATTEMPTS = 3          # order attempts per window
MIN_SHARES = 5.0          # Polymarket minimum order size
# Taker fee = shares * rate * price * (1 - price)  (docs.polymarket.com/trading/fees)
FEE_RATE = {"btc": 0.05, "eth": 0.01, "sol": 0.01}

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.env")
TRADES_CSV = os.path.join(HERE, "live_trades.csv")
SUMMARY_TXT = os.path.join(HERE, "live_summary.txt")
PENDING_JSON = os.path.join(HERE, "live_pending.json")
STOP_FILE = os.path.join(HERE, "STOP")

TRADE_FIELDS = ["mode", "time_utc", "asset", "window_utc", "slug", "side", "seconds_left",
                "avg_price", "shares", "cost_usd", "fee_usd", "winner", "result", "pnl_usd",
                "order_id", "claim"]

DEFAULTS = {"LIVE": "no", "STAKE_USD": "5", "DAILY_LOSS_LIMIT_USD": "20",
            "MAX_TRADES_PER_DAY": "150", "ASSETS": "btc,eth,sol", "MIN_PRICE": "0.90",
            "MAX_PRICE": "0.99", "ENTRY_WINDOW": "30", "MIN_SECONDS_LEFT": "3",
            "PRIVATE_KEY": "", "WALLET_ADDRESS": "", "RELAYER_API_KEY": "",
            "RELAYER_API_KEY_ADDRESS": ""}


class ConfigError(Exception):
    pass


# ---------------- small helpers ----------------
def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    print(f"[{utc(time.time())} UTC] {msg}", flush=True)


def short(err, n=160):
    text = str(err).replace("\n", " ")
    return text if len(text) <= n else text[:n] + "..."


def http_json(url, data=None, timeout=8, tries=3):
    headers = {"User-Agent": "polymarket-penny-picker/1.0", "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    last_err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # network hiccup: wait a bit and retry
            last_err = e
            time.sleep(0.5 * (i + 1))
    raise last_err


def append_csv(path, fields, row):
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerow(row)


def read_trades():
    if not os.path.exists(TRADES_CSV):
        return []
    with open(TRADES_CSV) as f:
        return list(csv.DictReader(f))


# ---------------- settings ----------------
def load_config(path=CONFIG_PATH):
    raw = dict(DEFAULTS)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                value = value.split(" #", 1)[0].strip().strip('"').strip("'")
                raw[key.strip().upper()] = value
    try:
        cfg = {
            "live": raw["LIVE"].strip().lower() in ("yes", "y", "true", "1"),
            "stake": float(raw["STAKE_USD"]),
            "daily_loss_limit": float(raw["DAILY_LOSS_LIMIT_USD"]),
            "max_trades_per_day": int(raw["MAX_TRADES_PER_DAY"]),
            "assets": [a.strip().lower() for a in raw["ASSETS"].split(",") if a.strip()],
            "min_price": float(raw["MIN_PRICE"]),
            "max_price": float(raw["MAX_PRICE"]),
            "entry_window": float(raw["ENTRY_WINDOW"]),
            "min_seconds_left": float(raw["MIN_SECONDS_LEFT"]),
            "private_key": raw["PRIVATE_KEY"].strip(),
            "wallet": raw["WALLET_ADDRESS"].strip(),
            "relayer_key": raw["RELAYER_API_KEY"].strip(),
            "relayer_address": raw["RELAYER_API_KEY_ADDRESS"].strip(),
        }
    except ValueError as e:
        raise ConfigError(f"a number in config.env is not valid ({e})")
    if not 0.5 <= cfg["min_price"] < cfg["max_price"] <= 0.99:
        raise ConfigError("MIN_PRICE and MAX_PRICE must be between 0.50 and 0.99, MIN below MAX")
    if cfg["stake"] < 5 or cfg["stake"] > 1000:
        raise ConfigError("STAKE_USD must be between 5 and 1000 (Polymarket needs at least 5 shares)")
    if cfg["daily_loss_limit"] <= 0:
        raise ConfigError("DAILY_LOSS_LIMIT_USD must be above 0")
    if not 5 <= cfg["entry_window"] <= 120 or not 1 <= cfg["min_seconds_left"] < cfg["entry_window"]:
        raise ConfigError("ENTRY_WINDOW must be 5-120 and MIN_SECONDS_LEFT 1 to below ENTRY_WINDOW")
    unknown = [a for a in cfg["assets"] if a not in FEE_RATE]
    if unknown or not cfg["assets"]:
        raise ConfigError(f"ASSETS can only use btc, eth, sol (got {raw['ASSETS']})")
    if cfg["live"]:
        if not cfg["private_key"] or "YOUR" in cfg["private_key"].upper():
            raise ConfigError("LIVE=yes needs PRIVATE_KEY in config.env")
        if not cfg["wallet"].startswith("0x") or len(cfg["wallet"]) != 42:
            raise ConfigError("LIVE=yes needs WALLET_ADDRESS (0x..., from your polymarket.com profile menu)")
    return cfg


# ---------------- Polymarket public reads ----------------
def get_market(asset, start):
    """Token ids and condition id of the window, or None if not listed yet."""
    slug = f"{asset}-updown-5m-{start}"
    events = http_json(f"{GAMMA}/events?slug={slug}")
    if not events:
        return None
    market = (events[0].get("markets") or [None])[0]
    if not market:
        return None
    outcomes = json.loads(market["outcomes"])
    tokens = json.loads(market["clobTokenIds"])
    return {"slug": slug, "tokens": dict(zip(outcomes, tokens)), "cond": market.get("conditionId", "")}


def get_quotes(tokens):
    """{'Up': {'asks': [(price, size), ...cheapest first], 'bid': best bid}, 'Down': {...}}.

    Polymarket also matches a buy of one side with a bid on the other side
    (a bid of b on Up = an offer of 1 - b on Down), so both books count.
    """
    books = http_json(f"{CLOB}/books", data=[{"token_id": t} for t in tokens.values()])
    by_id = {b.get("asset_id"): b for b in books}
    raw = {}
    for name, token_id in tokens.items():
        book = by_id.get(token_id) or {}
        raw[name] = ([(float(a["price"]), float(a["size"])) for a in book.get("asks", [])],
                     [(float(b["price"]), float(b["size"])) for b in book.get("bids", [])])
    out = {}
    for name in raw:
        other = [n for n in raw if n != name]
        o_asks, o_bids = raw[other[0]] if other else ([], [])
        asks = sorted(raw[name][0] + [(round(1 - p, 6), sz) for p, sz in o_bids])
        bids = [p for p, _ in raw[name][1]] + [round(1 - p, 6) for p, _ in o_asks]
        out[name] = {"asks": asks, "bid": max(bids) if bids else None}
    return out


def pick_leader(quotes):
    """The side the book says is more likely to win, and the price to buy it (None if nobody sells)."""
    def mid(q):
        vals = [v for v in ((q["asks"][0][0] if q["asks"] else None), q["bid"]) if v is not None]
        return sum(vals) / len(vals) if vals else None
    mids = {side: mid(q) for side, q in quotes.items()}
    known = {s: m for s, m in mids.items() if m is not None}
    if not known:
        return None, None
    side = max(known, key=known.get)
    asks = quotes[side]["asks"]
    return side, (asks[0][0] if asks else None)


def get_winner(slug):
    """'Up' / 'Down' once the market is settled, else None."""
    events = http_json(f"{GAMMA}/events?slug={slug}")
    if not events:
        return None
    market = (events[0].get("markets") or [None])[0]
    if not market or not market.get("closed"):
        return None
    prices = [float(p) for p in json.loads(market["outcomePrices"])]
    outcomes = json.loads(market["outcomes"])
    if max(prices) < 0.99:
        return None
    return outcomes[prices.index(max(prices))]


def simulate_buy(asks, max_price, stake, fee_rate):
    """Walk the asks up to max_price. Returns (cost, shares, avg_price, fee) or None."""
    cost = shares = fee = 0.0
    for price, size in asks:
        if price > max_price or cost >= stake - 1e-9:
            break
        take_usd = min(size * price, stake - cost)
        got = take_usd / price
        cost += take_usd
        shares += got
        fee += got * fee_rate * price * (1 - price)
    if shares < MIN_SHARES:
        return None
    return cost, shares, cost / shares, fee


# ---------------- exchanges ----------------
class DryRunExchange:
    """No orders: fills are worked out from the real order book."""
    live = False
    can_claim = False

    def describe(self):
        return "DRY RUN - no real orders, no money"

    def setup(self):
        pass

    def balance(self):
        return None

    def buy(self, asset_id, amount, max_price, asks, fee_rate):
        fill = simulate_buy(asks, max_price, amount, fee_rate)
        if not fill:
            return None, "not enough sellers under the price cap"
        cost, shares, avg, fee = fill
        return {"cost": cost, "shares": shares, "avg": avg, "fee": fee, "order_id": "dry-run"}, None

    def claim(self, condition_id):
        return "dry run"

    def close(self):
        pass


class LiveExchange:
    """Real orders through the official Polymarket SDK (pip package: polymarket-client)."""
    live = True

    def __init__(self, cfg):
        try:
            from polymarket import RelayerApiKey, SecureClient
        except ImportError:
            raise ConfigError("the Polymarket SDK is not installed: double-click setup.command first")
        api_key = None
        if cfg["relayer_key"] and cfg["relayer_address"]:
            api_key = RelayerApiKey(key=cfg["relayer_key"], address=cfg["relayer_address"])
        self.can_claim = api_key is not None
        self.client = SecureClient.create(private_key=cfg["private_key"], wallet=cfg["wallet"],
                                          api_key=api_key)

    def describe(self):
        return f"LIVE - real money - wallet {self.client.wallet} ({self.client.wallet_type})"

    def setup(self):
        if not self.can_claim:
            log("No Relayer API key: winnings will NOT be claimed automatically (claim them on polymarket.com)")
            return
        try:
            self.client.setup_trading_approvals().wait()
            log("Trading approvals checked")
        except Exception as e:
            log(f"Could not check approvals ({e.__class__.__name__}: {short(e)}); the first order will try")

    def balance(self):
        return self.client.get_balance_allowance(asset_type="COLLATERAL").balance / 1e6

    def buy(self, asset_id, amount, max_price, asks, fee_rate):
        try:
            res = self.client.place_market_order(asset_id=asset_id, side="BUY", amount=f"{amount:.2f}",
                                                 max_price=f"{max_price:.2f}", order_type="FAK")
        except Exception as e:
            return None, f"{e.__class__.__name__}: {short(e)}"
        if not getattr(res, "ok", False):
            return None, f"rejected ({getattr(res, 'code', '?')}): {short(getattr(res, 'message', ''))}"
        spent, shares = float(res.making_amount), float(res.taking_amount)
        if spent <= 0 or shares <= 0:
            return None, f"accepted but nothing filled (status {getattr(res, 'status', '?')})"
        if spent > shares:  # a BUY pays pUSD for shares; price < 1 means pUSD < shares
            spent, shares = shares, spent
        avg = spent / shares
        fee = shares * fee_rate * avg * (1 - avg)
        return {"cost": spent, "shares": shares, "avg": avg, "fee": fee, "order_id": res.order_id}, None

    def claim(self, condition_id):
        if not self.can_claim:
            return "claim on polymarket.com"
        try:
            self.client.redeem_positions(condition_id=condition_id).wait()
            return "claimed"
        except Exception as e:
            return f"claim failed ({e.__class__.__name__}) - claim on polymarket.com"

    def close(self):
        try:
            self.client.close()
        except Exception:
            pass


# ---------------- bookkeeping ----------------
def settle(trade, winner):
    won = trade["side"] == winner
    pnl = (trade["shares"] - trade["cost_usd"] if won else -trade["cost_usd"]) - trade["fee_usd"]
    row = dict(trade)
    row.update({"winner": winner, "result": "WIN" if won else "LOSS", "pnl_usd": round(pnl, 4)})
    for k in ("avg_price", "shares", "cost_usd", "fee_usd"):
        row[k] = round(row[k], 4)
    return row


def today_stats(pending):
    """(realized pnl today, trades opened today) - UTC day."""
    day = utc(time.time())[:10]
    rows = [r for r in read_trades() if r["time_utc"][:10] == day]
    opened = len(rows) + sum(1 for t in pending.values() if t["time_utc"][:10] == day)
    return sum(float(r["pnl_usd"]) for r in rows), opened


def write_summary(cfg, exchange_text, balance=None):
    rows = read_trades()
    mode = "LIVE" if cfg["live"] else "DRY"
    lines = [f"Polymarket Penny Picker - {exchange_text}", f"Updated: {utc(time.time())} UTC",
             f"Rule: buy the leader at {cfg['min_price']:.2f}-{cfg['max_price']:.2f} in the last "
             f"{cfg['entry_window']:.0f}s | ${cfg['stake']:.0f} per trade | daily loss limit "
             f"${cfg['daily_loss_limit']:.0f} | max {cfg['max_trades_per_day']} trades/day"]
    if balance is not None:
        lines.append(f"Wallet balance: ${balance:.2f} pUSD")
    lines.append("")

    def block(name, rs):
        if not rs:
            return [f"{name}: no trades yet"]
        wins = sum(r["result"] == "WIN" for r in rs)
        cost = sum(float(r["cost_usd"]) for r in rs)
        pnl = sum(float(r["pnl_usd"]) for r in rs)
        avg_p = sum(float(r["avg_price"]) for r in rs) / len(rs)
        return [f"{name}: {len(rs)} trades | wins {wins} ({100 * wins / len(rs):.1f}%) | "
                f"avg price {avg_p:.3f} | net ${pnl:+.2f} | ROI {100 * pnl / cost:+.2f}%"]

    mine = [r for r in rows if r.get("mode", "LIVE") == mode]
    day = utc(time.time())[:10]
    lines += block(f"TODAY ({mode})", [r for r in mine if r["time_utc"][:10] == day])
    lines += block(f"ALL ({mode})", mine)
    for a in cfg["assets"]:
        lines += block(f"  {a.upper()}", [r for r in mine if r["asset"] == a])
    lines += ["", "Break-even: the win rate must stay above the average price you pay (plus fees).",
              "Pause: create a file named STOP in this folder. Stop: Ctrl+C."]
    with open(SUMMARY_TXT, "w") as f:
        f.write("\n".join(lines) + "\n")
    return lines


def load_pending():
    if os.path.exists(PENDING_JSON):
        try:
            with open(PENDING_JSON) as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_pending(pending):
    with open(PENDING_JSON, "w") as f:
        json.dump(pending, f)


def blocked_reason(cfg, pending, balance):
    """Why no new trade may start now, or None."""
    if os.path.exists(STOP_FILE):
        return "STOP file found - paused"
    pnl_today, opened_today = today_stats(pending)
    if pnl_today <= -cfg["daily_loss_limit"]:
        return f"daily loss limit reached (${pnl_today:.2f}) - resting until tomorrow (UTC)"
    if opened_today >= cfg["max_trades_per_day"]:
        return f"{opened_today} trades today - daily maximum reached"
    if balance is not None and balance < cfg["stake"]:
        return f"balance ${balance:.2f} is below the ${cfg['stake']:.0f} stake - claim winnings or deposit"
    return None


# ---------------- main loop ----------------
def main(cfg=None, exchange=None):
    cfg = cfg or load_config()
    if exchange is None:
        exchange = LiveExchange(cfg) if cfg["live"] else DryRunExchange()
    text = exchange.describe()
    log(text)
    if exchange.live:
        log("REAL ORDERS ARE ON. Ctrl+C to stop, or create a file named STOP to pause.")
    exchange.setup()
    log(f"Assets {', '.join(a.upper() for a in cfg['assets'])} | buy leader at {cfg['min_price']}-"
        f"{cfg['max_price']} in last {cfg['entry_window']:.0f}s | ${cfg['stake']:.0f}/trade")

    balance, balance_at = None, 0.0
    windows = {}
    pending = load_pending()
    for key, trade in pending.items():
        asset, start = key.split(":")
        windows[key] = {"asset": asset, "start": int(start), "slug": trade["slug"], "tokens": None,
                        "cond": trade.get("cond", ""), "done": True, "attempts": 0, "checked": 0}
    last_block = None

    def refresh_balance(force=False):
        nonlocal balance, balance_at
        if not exchange.live or (not force and time.time() - balance_at < 300):
            return
        try:
            balance, balance_at = exchange.balance(), time.time()
        except Exception as e:
            log(f"balance check failed ({e.__class__.__name__}: {short(e)})")
            balance_at = time.time()

    refresh_balance(force=True)
    lines = write_summary(cfg, text, balance)
    if balance is not None:
        log(f"Wallet balance: ${balance:.2f} pUSD")
    log(next(l for l in lines if l.startswith("TODAY")))

    while True:
        now = time.time()
        start = int(now // WINDOW * WINDOW)
        left = start + WINDOW - now
        refresh_balance()

        # 1) the current window, near its end
        if left <= WATCH_FROM:
            for asset in cfg["assets"]:
                key = f"{asset}:{start}"
                w = windows.get(key)
                if w is None:
                    try:
                        m = get_market(asset, start)
                    except Exception as e:
                        log(f"{asset.upper()}: market lookup failed ({e.__class__.__name__}), retrying")
                        continue
                    if not m:
                        continue
                    w = windows[key] = {"asset": asset, "start": start, "slug": m["slug"],
                                        "tokens": m["tokens"], "cond": m["cond"], "done": False,
                                        "attempts": 0, "checked": 0}
                if w["done"] or not w["tokens"]:
                    continue
                left_now = start + WINDOW - time.time()
                if not cfg["min_seconds_left"] <= left_now <= cfg["entry_window"]:
                    continue
                try:
                    quotes = get_quotes(w["tokens"])
                except Exception as e:
                    log(f"{asset.upper()}: order book read failed ({e.__class__.__name__})")
                    continue
                side, price = pick_leader(quotes)
                if side is None or price is None or not cfg["min_price"] <= price <= cfg["max_price"]:
                    continue
                reason = blocked_reason(cfg, pending, balance)
                if reason:
                    if reason != last_block:
                        log(reason)
                        last_block = reason
                    continue
                last_block = None
                cap = min(cfg["max_price"], round(price + 0.01, 2))
                w["attempts"] += 1
                fill, err = exchange.buy(w["tokens"][side], cfg["stake"], cap, quotes[side]["asks"],
                                         FEE_RATE[asset])
                left_now = start + WINDOW - time.time()
                if not fill:
                    log(f"{asset.upper()} {side} @ {price:.2f}: no fill ({err})")
                    if w["attempts"] >= MAX_ATTEMPTS:
                        w["done"] = True
                    continue
                w["done"] = True
                pending[key] = {"mode": "LIVE" if exchange.live else "DRY",
                                "time_utc": utc(time.time()), "asset": asset,
                                "window_utc": utc(start), "slug": w["slug"], "side": side,
                                "seconds_left": round(left_now, 1), "avg_price": fill["avg"],
                                "shares": fill["shares"], "cost_usd": fill["cost"],
                                "fee_usd": fill["fee"], "order_id": fill["order_id"],
                                "cond": w["cond"]}
                save_pending(pending)
                if balance is not None:
                    balance -= fill["cost"]
                log(f"{'BUY' if exchange.live else 'DRY BUY'} {asset.upper()} {side} @ {fill['avg']:.3f} | "
                    f"${fill['cost']:.2f} | {left_now:.0f}s left")

        # 2) settle windows that have ended
        for key in list(windows):
            w = windows[key]
            end = w["start"] + WINDOW
            if time.time() < end + 20 or time.time() - w["checked"] < 15:
                continue
            if key not in pending:
                del windows[key]
                continue
            w["checked"] = time.time()
            try:
                winner = get_winner(w["slug"])
            except Exception:
                winner = None
            if winner:
                trade = pending.pop(key)
                row = settle(trade, winner)
                row["claim"] = exchange.claim(trade.get("cond", "")) if row["result"] == "WIN" and exchange.live else ""
                row.pop("cond", None)
                append_csv(TRADES_CSV, TRADE_FIELDS, row)
                save_pending(pending)
                log(f"RESULT {w['asset'].upper()} {row['side']} -> {row['result']} ${row['pnl_usd']:+.2f}"
                    + (f" | {row['claim']}" if row["claim"] else ""))
                refresh_balance(force=True)
                lines = write_summary(cfg, text, balance)
                log(next(l for l in lines if l.startswith("TODAY")))
                del windows[key]
            elif time.time() > end + 3600:
                log(f"{w['slug']}: no result after 1 hour - check it on polymarket.com")
                trade = pending.pop(key)
                trade.update({"winner": "?", "result": "UNKNOWN", "pnl_usd": 0, "claim": "check on site"})
                trade.pop("cond", None)
                append_csv(TRADES_CSV, TRADE_FIELDS, trade)
                save_pending(pending)
                del windows[key]

        # 3) sleep until the next useful moment
        left = start + WINDOW - time.time()
        time.sleep(POLL_EVERY if left <= WATCH_FROM else min(5.0, max(0.5, left - WATCH_FROM)))


if __name__ == "__main__":
    ex = None
    try:
        conf = load_config()
        ex = LiveExchange(conf) if conf["live"] else DryRunExchange()
        main(conf, ex)
    except ConfigError as e:
        log(f"Setup problem: {e}")
    except KeyboardInterrupt:
        log("Stopped. Results are in live_summary.txt and live_trades.csv")
    finally:
        if ex is not None:
            ex.close()
