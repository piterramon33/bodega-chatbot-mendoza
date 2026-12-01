"""Point the Telegram bot at your public URL (e.g. the cloudflared tunnel).

    python scripts/set_webhook.py https://xxxx.trycloudflare.com
    python scripts/set_webhook.py --info
    python scripts/set_webhook.py --delete
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.services import build_telegram  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url", nargs="?", help="public https URL that reaches this app")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--delete", action="store_true")
    args = ap.parse_args()

    s = get_settings()
    tg = build_telegram(s)
    if tg is None:
        sys.exit("TELEGRAM_BOT_TOKEN is not set in .env")

    if args.info:
        res = tg.call("getWebhookInfo")
    elif args.delete:
        res = tg.call("deleteWebhook", drop_pending_updates=True)
    elif args.base_url:
        if not s.telegram_webhook_secret:
            print("warning: TELEGRAM_WEBHOOK_SECRET is empty; anyone who finds the URL can post to it")
        params = {
            "url": args.base_url.rstrip("/") + "/webhook/telegram",
            "allowed_updates": ["message", "edited_message"],
            "drop_pending_updates": True,
        }
        if s.telegram_webhook_secret:
            params["secret_token"] = s.telegram_webhook_secret
        res = tg.call("setWebhook", **params)
    else:
        ap.error("pass a base_url, --info or --delete")
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
