"""Run the Telegram bot with long polling: no tunnel, no public URL, ideal for a first test.

    python scripts/telegram_polling.py

It removes any webhook first (Telegram does not allow both at the same time).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services import build_engine, build_notifier, build_telegram  # noqa: E402


def main() -> None:
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    s = get_settings()
    tg = build_telegram(s)
    if tg is None:
        sys.exit("TELEGRAM_BOT_TOKEN is not set in .env")
    engine = build_engine(s, build_notifier(s, tg))
    tg.call("deleteWebhook")
    me = tg.call("getMe")["result"]
    print(f"Polling as @{me['username']} · Ctrl+C to stop")
    offset = None
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "edited_message"]}
            if offset is not None:
                params["offset"] = offset
            updates = tg.call("getUpdates", **params)["result"]
        except httpx.HTTPError as e:
            # httpx puts the request URL (which contains the bot token) in the message
            print("telegram error, retrying in 5 s:", str(e).replace(tg.token, "<token>"), flush=True)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            for msg in tg.parse(update):
                t = time.time()
                reply = engine.handle(msg.channel, msg.user_id, msg.text)
                try:
                    tg.send_sync(msg.chat_id, reply.text)
                except httpx.HTTPError as e:
                    print("could not send the reply:", str(e).replace(tg.token, "<token>"), flush=True)
                rewritten = f" query={reply.query!r}" if reply.query else ""
                print(f"[{time.time() - t:.1f}s] intent={reply.intent} handoff={reply.handoff} "
                      f"booking={reply.booking_id} sources={list(reply.sources)}{rewritten}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
