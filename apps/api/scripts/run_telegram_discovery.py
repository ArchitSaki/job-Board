"""Script to trigger pan-India discovery and dispatch instant Telegram alerts."""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

# Ensure app package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.workers.tasks import task_discover_all_india, _send_telegram


def run_once() -> dict:
    print(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Starting discovery run...", flush=True)
    _send_telegram(
        "🔎 <b>JobPilot Pan-India Discovery Started</b>\n\n"
        "Scanning verified Indian tech companies, MNCs, and startup boards:\n"
        f"• <b>Sources:</b> {', '.join(settings.job_sources_enabled)}\n"
        "• <b>Target:</b> Top Indian tech hubs (Bangalore, Pune, Hyderabad, Mumbai, Delhi-NCR, Chennai, etc.)\n\n"
        "<i>You will receive job cards and a summary when the scan completes!</i>"
    )
    result = task_discover_all_india()
    print("\n" + "=" * 60, flush=True)
    print("Discovery Completed Successfully!", flush=True)
    print("=" * 60, flush=True)
    for k, v in result.items():
        print(f"  {k}: {v}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="JobPilot Pan-India Discovery & Telegram Bot")
    parser.add_argument(
        "--interval",
        type=int,
        default=0,
        help="Polling interval in minutes for continuous background runs (e.g. 30). If 0, runs once and exits.",
    )
    args = parser.parse_args()

    print("=" * 60, flush=True)
    print("JobPilot Live Discovery & Telegram Dispatcher", flush=True)
    print("=" * 60, flush=True)
    print(f"Telegram Bot Token configured: {'Yes' if settings.telegram_bot_token else 'No'}", flush=True)
    print(f"Telegram Chat ID configured:  {'Yes' if settings.telegram_chat_id else 'No'}", flush=True)
    print(f"Enabled sources: {settings.job_sources_enabled}", flush=True)
    print(f"Match threshold: {settings.alert_match_threshold}%", flush=True)
    print(f"Mode: {'Continuous (every ' + str(args.interval) + ' min)' if args.interval > 0 else 'Single Run'}", flush=True)
    print("-" * 60, flush=True)

    if args.interval <= 0:
        run_once()
        return

    print(f"Starting continuous polling loop every {args.interval} minutes. Press Ctrl+C to stop.", flush=True)
    while True:
        try:
            run_once()
        except Exception as exc:
            print(f"\n[ERROR] Discovery pass failed: {exc}", file=sys.stderr, flush=True)
            _send_telegram(f"⚠️ <b>JobPilot Discovery Encountered an Error:</b> {exc}")

        print(f"\nSleeping for {args.interval} minutes until next scheduled scan...", flush=True)
        time.sleep(args.interval * 60)


if __name__ == "__main__":
    main()
