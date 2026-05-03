"""
main.py — Central scheduler for the Job Alert Bot system.

This is the ONE file you run to start everything:
    python main.py

What it does:
  1. Initializes the database
  2. Sends startup messages to all 4 Telegram bots
  3. Schedules scrapers to run automatically:
     - Naukri, Indeed, Internshala: every 10 minutes
     - LinkedIn (Apify): twice daily at 9:30 AM and 2:30 PM IST
     - Health check: every 6 hours
  4. Keeps running forever until you stop it (Ctrl+C)

Deployment:
  - Locally: python main.py
  - Render.com: set start command to "python main.py"
"""

import logging
import time
import signal
import sys
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
import pytz

from config import (
    NAUKRI_BOT_TOKEN,
    INDEED_BOT_TOKEN,
    INTERNSHALA_BOT_TOKEN,
    LINKEDIN_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
)
from database import init_db
from telegram_utils import send_health_check, send_startup_message

# ─────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("main")

# Suppress noisy APScheduler debug logs
logging.getLogger("apscheduler").setLevel(logging.WARNING)

# India Standard Time
IST = pytz.timezone("Asia/Kolkata")


# ─────────────────────────────────────────────
# JOB WRAPPER FUNCTIONS
# Each wraps the bot's run() in a try/except so one crash
# never kills the entire scheduler.
# ─────────────────────────────────────────────

def job_naukri():
    """Runs the Naukri scraper and sends alerts."""
    try:
        from naukri.bot import run
        logger.info("--- NAUKRI JOB TRIGGERED ---")
        run()
    except Exception as e:
        logger.error("Naukri job crashed: %s", e, exc_info=True)


def job_indeed():
    """Runs the Indeed scraper and sends alerts."""
    try:
        from indeed.bot import run
        logger.info("--- INDEED JOB TRIGGERED ---")
        run()
    except Exception as e:
        logger.error("Indeed job crashed: %s", e, exc_info=True)


def job_internshala():
    """Runs the Internshala scraper and sends alerts."""
    try:
        from internshala.bot import run
        logger.info("--- INTERNSHALA JOB TRIGGERED ---")
        run()
    except Exception as e:
        logger.error("Internshala job crashed: %s", e, exc_info=True)


def job_linkedin():
    """Runs the LinkedIn scraper and sends alerts."""
    try:
        from linkedin.bot import run
        logger.info("--- LINKEDIN JOB TRIGGERED ---")
        run()
    except Exception as e:
        logger.error("LinkedIn job crashed: %s", e, exc_info=True)


def job_health_check():
    """Sends health check message to all 4 bots."""
    try:
        logger.info("--- HEALTH CHECK TRIGGERED ---")
        tokens = {
            "naukri": NAUKRI_BOT_TOKEN,
            "indeed": INDEED_BOT_TOKEN,
            "internshala": INTERNSHALA_BOT_TOKEN,
            "linkedin": LINKEDIN_BOT_TOKEN,
        }
        send_health_check(tokens, TELEGRAM_CHAT_ID)
    except Exception as e:
        logger.error("Health check crashed: %s", e, exc_info=True)


# ─────────────────────────────────────────────
# SEND STARTUP MESSAGES
# Notifies all 4 bots that the system is starting up
# ─────────────────────────────────────────────

def send_all_startup_messages():
    """Sends a startup message to each bot."""
    logger.info("Sending startup messages to all bots...")
    bots = [
        ("naukri", NAUKRI_BOT_TOKEN),
        ("indeed", INDEED_BOT_TOKEN),
        ("internshala", INTERNSHALA_BOT_TOKEN),
        ("linkedin", LINKEDIN_BOT_TOKEN),
    ]
    for portal, token in bots:
        send_startup_message(token, TELEGRAM_CHAT_ID, portal)
        time.sleep(0.3)
    logger.info("All startup messages sent.")


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

def main():
    """
    Main entry point.
    Sets up the scheduler, sends startup messages,
    runs the first scrape immediately, then loops forever.
    """
    logger.info("=" * 60)
    logger.info("  JOB ALERT BOT - Starting up")
    logger.info("  Time: %s", datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"))
    logger.info("=" * 60)

    # Step 1: Initialize database
    logger.info("Step 1: Initializing database...")
    init_db()

    # Step 2: Send startup messages
    logger.info("Step 2: Sending startup messages...")
    send_all_startup_messages()

    # Step 3: Create scheduler
    logger.info("Step 3: Setting up scheduler...")
    scheduler = BlockingScheduler(timezone=IST)

    # ── Naukri: every 10 minutes ──
    scheduler.add_job(
        job_naukri,
        trigger=IntervalTrigger(minutes=10, timezone=IST),
        id="naukri_scraper",
        name="Naukri Scraper (every 10 min)",
        max_instances=1,             # Don't run 2 at the same time
        misfire_grace_time=120,      # If missed, run within 2 minutes
    )

    # ── Indeed: every 10 minutes, offset by 3 min to stagger requests ──
    scheduler.add_job(
        job_indeed,
        trigger=IntervalTrigger(minutes=10, timezone=IST),
        id="indeed_scraper",
        name="Indeed Scraper (every 10 min)",
        max_instances=1,
        misfire_grace_time=120,
    )

    # ── Internshala: every 10 minutes, offset by 6 min ──
    scheduler.add_job(
        job_internshala,
        trigger=IntervalTrigger(minutes=10, timezone=IST),
        id="internshala_scraper",
        name="Internshala Scraper (every 10 min)",
        max_instances=1,
        misfire_grace_time=120,
    )

    # ── LinkedIn: twice daily at 9:30 AM and 2:30 PM IST ──
    # Uses Apify credits, so not every 10 min
    scheduler.add_job(
        job_linkedin,
        trigger=CronTrigger(hour="9,14", minute="30", timezone=IST),
        id="linkedin_scraper",
        name="LinkedIn Scraper (9:30 AM & 2:30 PM)",
        max_instances=1,
        misfire_grace_time=300,
    )

    # ── Health check: every 6 hours ──
    scheduler.add_job(
        job_health_check,
        trigger=IntervalTrigger(hours=6, timezone=IST),
        id="health_check",
        name="Health Check (every 6 hours)",
        max_instances=1,
    )

    # Print scheduled jobs
    logger.info("")
    logger.info("Scheduled jobs:")
    for job in scheduler.get_jobs():
        logger.info("  [%s] %s", job.id, job.name)
    logger.info("")

    # Step 4: Run the first scrape immediately (don't wait 10 min)
    logger.info("Step 4: Running initial scrape for all portals...")
    logger.info("(This may take 1-2 minutes)\n")

    job_naukri()
    time.sleep(5)    # Short delay between scrapers

    job_indeed()
    time.sleep(5)

    job_internshala()
    # LinkedIn skipped on startup — uses Apify credits

    logger.info("")
    logger.info("=" * 60)
    logger.info("  Initial scrape complete!")
    logger.info("  Scheduler is now running. Press Ctrl+C to stop.")
    logger.info("=" * 60)
    logger.info("")

    # Step 5: Start the scheduler (blocks forever)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped. Goodbye!")
        scheduler.shutdown(wait=False)


# ─────────────────────────────────────────────
# GRACEFUL SHUTDOWN
# Handles Ctrl+C and SIGTERM (Render.com sends this on deploy)
# ─────────────────────────────────────────────

def handle_shutdown(signum, frame):
    """Handle shutdown signals gracefully."""
    logger.info("Received signal %s. Shutting down...", signum)
    sys.exit(0)


signal.signal(signal.SIGINT, handle_shutdown)
signal.signal(signal.SIGTERM, handle_shutdown)


if __name__ == "__main__":
    main()
