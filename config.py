"""
config.py — Central configuration file for Job Alert Bot
All sensitive tokens are read from environment variables.
Never hardcode tokens directly in this file.
"""

import os
from dotenv import load_dotenv

# Load .env file if it exists (local development only)
# On Render.com, env vars are set in the dashboard — no .env file needed
load_dotenv()

# ─────────────────────────────────────────────
# TELEGRAM BOT TOKENS
# Each bot is separate — created on BotFather
# ─────────────────────────────────────────────

# Token for the Naukri alerts bot
NAUKRI_BOT_TOKEN = os.environ.get("NAUKRI_BOT_TOKEN", "")

# Token for the Indeed alerts bot
INDEED_BOT_TOKEN = os.environ.get("INDEED_BOT_TOKEN", "")

# Token for the Internshala alerts bot
INTERNSHALA_BOT_TOKEN = os.environ.get("INTERNSHALA_BOT_TOKEN", "")

# Token for the LinkedIn alerts bot
LINKEDIN_BOT_TOKEN = os.environ.get("LINKEDIN_BOT_TOKEN", "")

# ─────────────────────────────────────────────
# TELEGRAM CHAT ID
# This is YOUR personal chat ID — same for all 4 bots
# Get it from @userinfobot on Telegram
# ─────────────────────────────────────────────

TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# ─────────────────────────────────────────────
# APIFY API TOKEN
# Used to run LinkedIn scraper via Apify cloud
# Get it from https://console.apify.com/account/integrations
# ─────────────────────────────────────────────

APIFY_API_TOKEN = os.environ.get("APIFY_API_TOKEN", "")

# ─────────────────────────────────────────────
# JOB SEARCH KEYWORDS
# The bot will search for jobs matching ANY of these keywords
# ─────────────────────────────────────────────

JOB_KEYWORDS = [
    "React",
    "Python",
    "Full Stack",
    "JavaScript",
    "Node.js",
]

# ─────────────────────────────────────────────
# JOB SEARCH LOCATION
# City to filter jobs by
# ─────────────────────────────────────────────

JOB_LOCATION = "Chennai"

# ─────────────────────────────────────────────
# SCRAPER SCHEDULE SETTINGS
# ─────────────────────────────────────────────

# How often (in seconds) Naukri, Indeed, Internshala are scraped
# 600 seconds = 10 minutes
SCRAPE_INTERVAL_SECONDS = 600

# LinkedIn scraper runs at these exact times daily (24-hour format)
LINKEDIN_SCRAPE_TIMES = ["09:30", "14:30"]

# ─────────────────────────────────────────────
# HEALTH CHECK SETTINGS
# ─────────────────────────────────────────────

# How often (in seconds) to send a health check message to Telegram
# 21600 seconds = 6 hours
HEALTH_CHECK_INTERVAL_SECONDS = 21600

# ─────────────────────────────────────────────
# DATABASE SETTINGS
# ─────────────────────────────────────────────

# SQLite database file path (stored inside the job-alert-bot folder)
DATABASE_PATH = os.path.join(os.path.dirname(__file__), "jobs.db")

# ─────────────────────────────────────────────
# SCRAPER REQUEST SETTINGS
# ─────────────────────────────────────────────

# How long to wait (in seconds) before giving up on a web request
REQUEST_TIMEOUT = 15

# Fake browser headers — makes the scraper look like a real Chrome browser
# Without this, some websites block automated requests
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/webp,*/*;q=0.8"
    ),
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

# ─────────────────────────────────────────────
# VALIDATION — Check that all required values are set
# Called once at startup to catch missing tokens early
# ─────────────────────────────────────────────

def validate_config():
    """
    Checks that all required environment variables are set.
    Prints a clear warning for each missing value.
    Returns True if everything is OK, False if something is missing.
    """
    required = {
        "NAUKRI_BOT_TOKEN": NAUKRI_BOT_TOKEN,
        "INDEED_BOT_TOKEN": INDEED_BOT_TOKEN,
        "INTERNSHALA_BOT_TOKEN": INTERNSHALA_BOT_TOKEN,
        "LINKEDIN_BOT_TOKEN": LINKEDIN_BOT_TOKEN,
        "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
        "APIFY_API_TOKEN": APIFY_API_TOKEN,
    }

    all_ok = True
    for name, value in required.items():
        if not value:
            # Empty string means the environment variable was not set
            print(f"[CONFIG ERROR] Missing environment variable: {name}")
            all_ok = False

    if all_ok:
        print("[CONFIG OK] All environment variables are set.")

    return all_ok
