"""
naukri/bot.py — NaukriJobsBot Telegram handler.

Connects the Naukri (Shine.com) scraper to the NaukriJobsBot.
Called by main.py every 10 minutes.
"""

import sys
import os
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import NAUKRI_BOT_TOKEN, TELEGRAM_CHAT_ID
from naukri.scraper import run_scraper
from telegram_utils import send_all_job_alerts, send_startup_message

logger = logging.getLogger("naukri.bot")

PORTAL = "naukri"


def run():
    """
    Full scrape-and-send cycle for Naukri.
    1. Runs the scraper to get new jobs
    2. Sends each new job as a Telegram message
    3. Saves sent jobs to the database
    Returns the number of alerts sent.
    """
    logger.info("[NAUKRI BOT] Starting scrape-and-send cycle...")
    try:
        new_jobs = run_scraper()
        sent = send_all_job_alerts(NAUKRI_BOT_TOKEN, TELEGRAM_CHAT_ID, new_jobs, PORTAL)
        logger.info("[NAUKRI BOT] Cycle complete. Sent %d alerts.", sent)
        return sent
    except Exception as e:
        logger.error("[NAUKRI BOT] Cycle failed: %s", e)
        return 0


def startup():
    """Sends startup confirmation message."""
    send_startup_message(NAUKRI_BOT_TOKEN, TELEGRAM_CHAT_ID, PORTAL)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    startup()
    run()
