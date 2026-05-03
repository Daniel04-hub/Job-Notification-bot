"""
internshala/bot.py — InternshalaJobsBot Telegram handler.

Connects the Internshala scraper to the InternshalaJobsBot.
Called by main.py every 10 minutes.
"""

import sys
import os
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import INTERNSHALA_BOT_TOKEN, TELEGRAM_CHAT_ID
from internshala.scraper import run_scraper
from telegram_utils import send_all_job_alerts, send_startup_message

logger = logging.getLogger("internshala.bot")

PORTAL = "internshala"


def run():
    """Full scrape-and-send cycle for Internshala."""
    logger.info("[INTERNSHALA BOT] Starting scrape-and-send cycle...")
    try:
        new_jobs = run_scraper()
        sent = send_all_job_alerts(INTERNSHALA_BOT_TOKEN, TELEGRAM_CHAT_ID, new_jobs, PORTAL)
        logger.info("[INTERNSHALA BOT] Cycle complete. Sent %d alerts.", sent)
        return sent
    except Exception as e:
        logger.error("[INTERNSHALA BOT] Cycle failed: %s", e)
        return 0


def startup():
    """Sends startup confirmation message."""
    send_startup_message(INTERNSHALA_BOT_TOKEN, TELEGRAM_CHAT_ID, PORTAL)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    startup()
    run()
