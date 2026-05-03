"""
linkedin/bot.py — LinkedInJobsBot Telegram handler.

Connects the LinkedIn (Apify) scraper to the LinkedInJobsBot.
Called by main.py at 9:30 AM and 2:30 PM daily.
"""

import sys
import os
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import LINKEDIN_BOT_TOKEN, TELEGRAM_CHAT_ID
from linkedin.scraper import run_scraper
from telegram_utils import send_all_job_alerts, send_startup_message

logger = logging.getLogger("linkedin.bot")

PORTAL = "linkedin"


def run():
    """Full scrape-and-send cycle for LinkedIn."""
    logger.info("[LINKEDIN BOT] Starting scrape-and-send cycle...")
    try:
        new_jobs = run_scraper()
        sent = send_all_job_alerts(LINKEDIN_BOT_TOKEN, TELEGRAM_CHAT_ID, new_jobs, PORTAL)
        logger.info("[LINKEDIN BOT] Cycle complete. Sent %d alerts.", sent)
        return sent
    except Exception as e:
        logger.error("[LINKEDIN BOT] Cycle failed: %s", e)
        return 0


def startup():
    """Sends startup confirmation message."""
    send_startup_message(LINKEDIN_BOT_TOKEN, TELEGRAM_CHAT_ID, PORTAL)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    startup()
    run()
