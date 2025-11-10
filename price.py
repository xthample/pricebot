import os, time, threading, requests
from collections import defaultdict
from telegram import Update
from telegram.ext import Updater, CommandHandler, CallbackContext

COINGECKO_BASE = "https://api.coingecko.com/api/v3"
SYMBOL_CACHE = {}          # map: symbol -> coingecko id
ALERTS = defaultdict(list) # map: chat_id -> list of dicts {symbol, vs, target, direction}

def cg_get(path, params=None):
    r = requests.get(f"{COINGECKO_BASE}{path}", params=params, timeout=15)
    r.raise_for_status()
    return r.json()

def resolve_symbol(symbol: str):
    s = symbol.lower()
    if s in SYMBOL_CACHE:
        return SYMBOL_CACHE[s]
    # load coin list (subset for speed: top 250 by mcap)
    data = cg_get("/coins/markets", params={"vs_currency":"usd","order":"market_cap_desc","per_page":250,"page":1})
    for c in data:
        SYMBOL_CACHE[c["symbol"].lower()] = c["id"]
        SYMBOL_CACHE[c["id"].lower()] = c["id"]
    return SYMBOL_CACHE.get(s)

def fetch_price(symbol: str, vs: str):
    cid = resolve_symbol(symbol)
    if not cid:
        return None
    vs = vs.lower()
    data = cg_get("/simple/price", params={"ids": cid, "vs_currencies": vs})
    if cid in data and vs in data[cid]:
        return float(data[cid][vs])
    return None

def format_price(p, vs):
    if vs.lower() in ("usd","eur","gbp"):
        return f"${p:,.2f}" if vs=="usd" else f"{p:,.2f} {vs.upper()}"
    if vs.lower()=="idr":
        return f"Rp{p:,.0f}"
    return f"{p:,.6f} {vs.upper()}"

def start(update: Update, _: CallbackContext):
    update.message.reply_text(
        "Hi! Commands:\n"
        "/price <symbol> [vs] — contoh: /price btc idr\n"
        "/alert <symbol> <target> [vs] — contoh: /alert btc 103000 usd\n"
        "/alerts — lihat alert aktif\n"
        "/cancel <symbol> — hapus alert utk koin tsb"
    )

def price_cmd(update: Update, _: CallbackContext):
    args = update.message.text.split()[1:]
    if not args: 
        update.message.reply_text("Contoh: /price btc [idr|usd]")
        return
    symbol = args[0]
    vs = args[1] if len(args)>1 else "usd"
    p = fetch_price(symbol, vs)
    if p is None:
        update.message.reply_text("Simbol tidak dikenal. Coba /price btc atau /price eth idr")
        return
    update.message.reply_text(f"{symbol.upper()} = {format_price(p, vs)}")

def alert_cmd(update: Update, _: CallbackContext):
    args = update.message.text.split()[1:]
    if len(args) < 2:
        update.message.reply_text("Contoh: /alert btc 103000 [usd|idr]")
        return
    symbol = args[0]
    target = float(args[1])
    vs = args[2] if len(args)>2 else "usd"
    p = fetch_price(symbol, vs)
    if p is None:
        update.message.reply_text("Simbol/mata uang tidak dikenali.")
        return
    direction = "up" if target > p else "down"
    ALERTS[update.effective_chat.id].append(
        {"symbol":symbol.lower(), "vs":vs.lower(), "target":target, "direction":direction}
    )
    update.message.reply_text(
        f"Alert diset: {symbol.upper()} {('naik ke ≥' if direction=='up' else 'turun ke ≤')} {target} {vs.upper()}.\n"
        f"Harga sekarang {format_price(p, vs)}"
    )

def list_alerts(update: Update, _: CallbackContext):
    items = ALERTS.get(update.effective_chat.id, [])
    if not items:
        update.message.reply_text("Tidak ada alert aktif.")
        return
    lines = []
    for a in items:
        lines.append(f"- {a['symbol'].upper()} {a['vs'].upper()} target {a['target']} ({'≥' if a['direction']=='up' else '≤'})")
    update.message.reply_text("Alert aktif:\n"+"\n".join(lines))

def cancel_cmd(update: Update, _: CallbackContext):
    args = update.message.text.split()[1:]
    if not args:
        update.message.reply_text("Contoh: /cancel btc")
        return
    sym = args[0].lower()
    before = len(ALERTS[update.effective_chat.id])
    ALERTS[update.effective_chat.id] = [a for a in ALERTS[update.effective_chat.id] if a["symbol"]!=sym]
    after = len(ALERTS[update.effective_chat.id])
    removed = before - after
    update.message.reply_text("Alert dibersihkan." if removed else "Tidak ada alert untuk simbol itu.")

def watcher(updater: Updater):
    while True:
        time.sleep(20)  # cek tiap 20 detik
        for chat_id, items in list(ALERTS.items()):
            remaining = []
            for a in items:
                p = fetch_price(a["symbol"], a["vs"])
                if p is None:
                    continue
                hit = (p >= a["target"]) if a["direction"]=="up" else (p <= a["target"])
                if hit:
                    try:
                        updater.bot.send_message(
                            chat_id=chat_id,
                            text=f"ALERT: {a['symbol'].upper()} {a['vs'].upper()} menyentuh {a['target']} (sekarang {p})"
                        )
                    except Exception:
                        pass
                else:
                    remaining.append(a)
            ALERTS[chat_id] = remaining

def main():
    token = os.getenv("BOT_TOKEN")
    if not token:
        print("Set env BOT_TOKEN= token BotFather")
        return
    updater = Updater(token, use_context=True)
    dp = updater.dispatcher
    dp.add_handler(CommandHandler("start", start))
    dp.add_handler(CommandHandler("price", price_cmd))
    dp.add_handler(CommandHandler("alert", alert_cmd))
    dp.add_handler(CommandHandler("alerts", list_alerts))
    dp.add_handler(CommandHandler("cancel", cancel_cmd))

    threading.Thread(target=watcher, args=(updater,), daemon=True).start()
    updater.start_polling()
    updater.idle()

if __name__ == "__main__":
    main()
