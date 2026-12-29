"""Run the Telegram bot with long polling: no tunnel, no public URL, ideal for a first test.

    python scripts/telegram_polling.py

It removes any webhook first (Telegram does not allow both at the same time).
If the network is down, at startup or later, it waits and retries instead of exiting.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if __name__ == "__main__":  # the imports below are heavy: minutes on a busy PC
    print("Loading the bot... this can take a few minutes on a busy PC", flush=True)

import httpx  # noqa: E402
import openai  # noqa: E402

from app.bot import admin  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.services import build_engine, build_notifier, build_telegram  # noqa: E402

RETRY_SECONDS = 5


def is_temporary(e: Exception) -> bool:
    """Network trouble or a provider outage: worth waiting for. A rejected token is not."""
    if isinstance(e, httpx.HTTPStatusError):
        return e.response.status_code not in (401, 404)  # what Telegram answers to a bad token
    return isinstance(e, (httpx.HTTPError, openai.APIConnectionError, openai.InternalServerError))


def retry(step, what: str, token: str):
    """Run step() until it works; anything that is not temporary is raised."""
    while True:
        try:
            return step()
        except Exception as e:
            if not is_temporary(e):
                raise
            # httpx puts the request URL (which contains the bot token) in the message
            print(f"{what} error, retrying in {RETRY_SECONDS} s:", str(e).replace(token, "<token>"), flush=True)
            time.sleep(RETRY_SECONDS)


def connect(tg) -> str:
    """Remove any webhook and return the bot's username, waiting for the network if needed."""
    try:
        retry(lambda: tg.call("deleteWebhook"), "telegram", tg.token)
        return retry(lambda: tg.call("getMe"), "telegram", tg.token)["result"]["username"]
    except httpx.HTTPStatusError as e:
        # "from None": the original traceback would print the token
        raise SystemExit(f"Telegram rejected TELEGRAM_BOT_TOKEN ({e.response.status_code}): check it in .env") from None


def main() -> None:
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    s = get_settings()
    tg = build_telegram(s)
    if tg is None:
        sys.exit("TELEGRAM_BOT_TOKEN is not set in .env")
    # building the index calls the embeddings API when docs/ changed since the last run
    engine = retry(lambda: build_engine(s, build_notifier(s, tg)), "index", tg.token)
    print(f"Polling as @{connect(tg)} · Ctrl+C to stop", flush=True)
    offset = None
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "edited_message"]}
            if offset is not None:
                params["offset"] = offset
            updates = tg.call("getUpdates", **params)["result"]
        except httpx.HTTPError as e:
            # httpx puts the request URL (which contains the bot token) in the message
            print(f"telegram error, retrying in {RETRY_SECONDS} s:", str(e).replace(tg.token, "<token>"), flush=True)
            time.sleep(RETRY_SECONDS)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            for msg in tg.parse(update):
                t = time.time()
                if admin.from_staff(msg, s.admin_chat_id) and (text := admin.handle(engine.store, msg.text)):
                    try:
                        tg.send_sync(msg.chat_id, text)
                    except httpx.HTTPError as e:
                        print("could not send the reply:", str(e).replace(tg.token, "<token>"), flush=True)
                    print(f"[{time.time() - t:.1f}s] staff command", flush=True)
                    continue
                reply = engine.handle(msg.channel, msg.user_id, msg.text)
                try:
                    tg.send_sync(msg.chat_id, reply.text)
                    engine.delivered(reply)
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
