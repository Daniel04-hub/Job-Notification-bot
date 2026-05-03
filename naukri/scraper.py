"""
naukri/scraper.py — Scraper for Indian job portals (Naukri replacement)

IMPORTANT NOTE:
Naukri.com has implemented mandatory reCAPTCHA on ALL their APIs and pages,
making direct scraping impossible without a browser/CAPTCHA solver.
This scraper uses Shine.com instead — which is owned by HT Media (Hindustan Times)
and covers the same Indian job market with the same companies and roles.

What this scraper does:
  1. Searches for each keyword (React, Python, Full Stack, etc.) in Chennai
  2. Extracts job title, company, salary, location, posted time, apply link
  3. Checks the database — skips jobs already seen
  4. Returns new jobs as a list of dictionaries
  5. Sends a Telegram error alert if anything fails
"""

import requests       # For making HTTP requests to Shine.com
import hashlib        # For creating unique job IDs from job data
import logging        # For printing what the scraper is doing
import time           # For adding delays between requests
import random         # For randomising delay length (avoids bot detection)
import sys            # For accessing the parent folder (config, database)
import os
from bs4 import BeautifulSoup  # For parsing HTML pages

# Add the parent folder (job-alert-bot/) to the Python path
# so we can import config.py and database.py from any subfolder
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    JOB_KEYWORDS,         # ["React", "Python", "Full Stack", ...]
    JOB_LOCATION,         # "Chennai"
    REQUEST_TIMEOUT,      # 15 seconds max per request
    NAUKRI_BOT_TOKEN,     # For sending error alerts via NaukriJobsBot
    TELEGRAM_CHAT_ID,
)

# Custom headers for Shine.com — we intentionally EXCLUDE Brotli ("br")
# from Accept-Encoding because the requests library cannot decompress it.
# If we send "br", Shine responds with Brotli-compressed data and
# response.text becomes garbled, causing BeautifulSoup to find 0 cards.
SCRAPER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",   # NO "br" (Brotli) here!
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}
from database import is_job_seen, save_job, init_db

# ─────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("naukri.scraper")

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

# Shine.com search URL pattern
# {keyword} and {location} are inserted per search
SHINE_SEARCH_URL = "https://www.shine.com/job-search/{keyword}-jobs-in-{location}/"

# Portal identifier stored in the database
PORTAL_NAME = "naukri"


# ─────────────────────────────────────────────
# SEND TELEGRAM ERROR ALERT
# If the scraper fails, send a message to your NaukriJobsBot immediately.
# Uses simple HTTP POST — no async needed here.
# ─────────────────────────────────────────────

def send_error_alert(error_message: str):
    """
    Sends a plain error message to your Telegram chat.
    Called whenever the scraper encounters a critical failure.
    """
    if not NAUKRI_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Cannot send error alert -- bot token or chat ID missing.")
        return

    url = f"https://api.telegram.org/bot{NAUKRI_BOT_TOKEN}/sendMessage"
    text = (
        "!! Naukri/Shine Scraper Error !!\n\n"
        f"{error_message}\n\n"
        "The scraper will retry in 10 minutes."
    )

    try:
        response = requests.post(
            url,
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": text,
            },
            timeout=10,
        )
        if response.status_code == 200:
            logger.info("Error alert sent to Telegram.")
        else:
            logger.warning("Telegram alert failed: %s", response.text)
    except Exception as e:
        logger.error("Could not send Telegram error alert: %s", e)


# ─────────────────────────────────────────────
# CREATE A UNIQUE JOB ID
# Uses the Shine.com job URL to create a stable, unique identifier.
# ─────────────────────────────────────────────

def make_job_id(apply_link: str, title: str, company: str) -> str:
    """
    Creates a unique, stable ID for a job.
    Extracts the numeric ID from the Shine URL if available.
    Falls back to an MD5 hash of title+company.
    """
    # Shine URLs look like: https://www.shine.com/jobs/react-dev/company/18962022
    # The last number (18962022) is the unique job ID
    if apply_link and "/" in apply_link:
        parts = apply_link.rstrip("/").split("/")
        # The last segment is usually the numeric ID
        if parts and parts[-1].isdigit():
            return f"shine_{parts[-1]}"

    # Fallback: hash title + company
    key = f"{title}-{company}"
    return "shine_" + hashlib.md5(key.encode()).hexdigest()


# ─────────────────────────────────────────────
# FORMAT KEYWORD FOR URL
# Shine.com expects "react-developer" not "React Developer"
# ─────────────────────────────────────────────

def format_keyword_for_url(keyword: str) -> str:
    """
    Converts a keyword like 'Full Stack' to 'full-stack-developer'
    for use in Shine.com search URLs.
    """
    # Replace spaces with hyphens and lowercase
    slug = keyword.strip().lower().replace(" ", "-").replace(".", "")
    # Add 'developer' suffix if not already present
    if "developer" not in slug and "stack" not in slug:
        slug = slug + "-developer"
    return slug


# ─────────────────────────────────────────────
# PARSE ONE JOB CARD FROM HTML
# Extracts all fields from a Shine.com job card div.
# ─────────────────────────────────────────────

def parse_job_card(card) -> dict:
    """
    Takes a BeautifulSoup element (one Shine.com job card) and extracts
    all the fields we need into a clean dict.
    Returns None if the card data is too incomplete.
    """
    try:
        # ── TITLE ──
        # <h3 class="jobCardNova_bigCardTopTitleHeading__...">
        #   <a href="https://www.shine.com/jobs/...">Full Stack Developer</a>
        # </h3>
        title_el = card.select_one("h3 a")
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title:
            return None

        # ── APPLY LINK ──
        # The <a> inside <h3> has the full Shine.com job page URL
        apply_link = title_el.get("href", "")
        if apply_link and not apply_link.startswith("http"):
            apply_link = "https://www.shine.com" + apply_link

        # ── COMPANY ──
        # <span class="jobCardNova_bigCardTopTitleName__... jdTruncationCompany">
        company_el = card.select_one("span[class*='jdTruncationCompany']")
        company = company_el.get_text(strip=True) if company_el else "Unknown Company"

        # ── EXPERIENCE ──
        # <span class="jobCardNova_bigCardCenterListExp__...">9 to 12 Yrs</span>
        exp_el = card.select_one("span[class*='bigCardCenterListExp']")
        experience = exp_el.get_text(strip=True) if exp_el else ""

        # ── LOCATION ──
        # Location is inside <div class="jobCardNova_bigCardLocation__...">
        # It may contain multiple cities separated by +N
        loc_el = card.select_one("div[class*='bigCardLocation']")
        if loc_el:
            # Get the first city text, stripping extra cities like "+3"
            location_text = loc_el.get_text(strip=True)
            # Clean up: "Chennai, Bangalore+3Bangalore, Hyderabad..."
            # Take everything before the first "+"
            if "+" in location_text:
                location = location_text.split("+")[0].strip().rstrip(",")
            else:
                location = location_text
        else:
            location = "Chennai"

        # ── SALARY ──
        # Shine sometimes shows salary in a separate span
        salary_el = card.select_one("span[class*='salary']") or card.select_one("span[class*='Salary']")
        salary = salary_el.get_text(strip=True) if salary_el else "Not disclosed"

        # ── POSTED TIME ──
        # <span class="jobCardNova_postedData__...">posted 2 weeks ago</span>
        posted_el = card.select_one("span[class*='postedData']")
        posted_time = posted_el.get_text(strip=True) if posted_el else "Recently"
        # Clean: remove the word "posted" prefix
        posted_time = posted_time.replace("posted", "").strip()

        # ── JOB ID ──
        job_id = make_job_id(apply_link, title, company)

        return {
            "job_id": job_id,
            "title": title,
            "company": company,
            "location": location,
            "salary": salary,
            "experience": experience,
            "posted_time": posted_time if posted_time else "Recently",
            "apply_link": apply_link if apply_link else "https://www.shine.com/",
        }

    except Exception as e:
        logger.warning("Failed to parse job card: %s", e)
        return None


# ─────────────────────────────────────────────
# SCRAPE ONE KEYWORD
# Fetches the Shine.com search page for one keyword and parses all cards.
# ─────────────────────────────────────────────

def scrape_keyword(keyword: str) -> list:
    """
    Fetches jobs for a single keyword from Shine.com.
    Returns a list of parsed job dicts (only new, unseen jobs).
    Returns an empty list if the request fails or returns no jobs.
    """
    # Build URL like: https://www.shine.com/job-search/react-developer-jobs-in-chennai/
    url_keyword = format_keyword_for_url(keyword)
    url = SHINE_SEARCH_URL.format(
        keyword=url_keyword,
        location=JOB_LOCATION.lower(),
    )

    try:
        logger.info("Fetching jobs: keyword='%s', URL='%s'", keyword, url)

        response = requests.get(
            url,
            headers=SCRAPER_HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        # ── HTTP ERROR HANDLING ──
        if response.status_code == 403:
            raise Exception(
                f"Shine.com blocked the request (HTTP 403) for keyword '{keyword}'. "
                "IP may be temporarily blocked."
            )

        if response.status_code == 429:
            raise Exception(
                f"Rate limit hit (HTTP 429) for keyword '{keyword}'. "
                "Too many requests."
            )

        if response.status_code != 200:
            raise Exception(
                f"Shine.com returned HTTP {response.status_code} for keyword '{keyword}'."
            )

        # ── PARSE HTML ──
        soup = BeautifulSoup(response.text, "lxml")

        # Find all job cards — Shine uses <div class="jdbigCard">
        cards = soup.select("div.jdbigCard")

        if not cards:
            logger.info("No job cards found for keyword '%s'.", keyword)
            return []

        logger.info("Found %d job cards for keyword '%s'.", len(cards), keyword)

        # ── PARSE AND FILTER NEW JOBS ──
        new_jobs = []
        for card in cards:
            parsed = parse_job_card(card)
            if parsed is None:
                continue

            # Only include jobs we haven't seen before
            if not is_job_seen(parsed["job_id"], PORTAL_NAME):
                new_jobs.append(parsed)
            else:
                logger.debug("Skipping already-seen job: %s", parsed["job_id"])

        logger.info("New unseen jobs for '%s': %d", keyword, len(new_jobs))
        return new_jobs

    except requests.exceptions.ConnectionError:
        raise Exception(
            f"Could not connect to Shine.com for keyword '{keyword}'. "
            "Check your internet connection."
        )

    except requests.exceptions.Timeout:
        raise Exception(
            f"Request timed out after {REQUEST_TIMEOUT}s for keyword '{keyword}'."
        )


# ─────────────────────────────────────────────
# MAIN SCRAPE FUNCTION
# Called by main.py every 10 minutes.
# Loops through all keywords and collects new jobs.
# ─────────────────────────────────────────────

def run_scraper() -> list:
    """
    Main entry point. Scrapes all keywords and returns all new jobs found.

    - Loops through JOB_KEYWORDS from config.py
    - Adds a random 2-5 second delay between each keyword
    - Catches errors per-keyword so one failure doesn't stop others
    - Sends a Telegram error alert if ALL keywords fail

    Returns a list of new job dicts ready to be sent as Telegram messages.
    """
    logger.info("=== Naukri (Shine.com) scraper started ===")
    init_db()

    all_new_jobs = []
    errors = []

    for i, keyword in enumerate(JOB_KEYWORDS):
        try:
            new_jobs = scrape_keyword(keyword)
            all_new_jobs.extend(new_jobs)

        except Exception as e:
            error_msg = str(e)
            logger.error("Error scraping keyword '%s': %s", keyword, error_msg)
            errors.append(f"'{keyword}': {error_msg}")

        # Random delay between keywords: 2 to 5 seconds
        if i < len(JOB_KEYWORDS) - 1:
            delay = random.uniform(2, 5)
            logger.info("Waiting %.1f seconds before next keyword...", delay)
            time.sleep(delay)

    # If EVERY keyword failed, send one combined error alert
    if errors and len(errors) == len(JOB_KEYWORDS):
        combined_error = "All keyword searches failed:\n" + "\n".join(errors)
        logger.error(combined_error)
        send_error_alert(combined_error)
    elif errors:
        logger.warning("Some keywords failed: %s", "; ".join(errors))

    logger.info("=== Naukri (Shine.com) scraper finished. New jobs: %d ===", len(all_new_jobs))
    return all_new_jobs


# ─────────────────────────────────────────────
# SELF-TEST — Run this file directly to test
# Command: cd job-alert-bot && python naukri/scraper.py
# ─────────────────────────────────────────────

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    print("\n=== Naukri (Shine.com) Scraper Self-Test ===\n")

    jobs = run_scraper()

    if jobs:
        print(f"\n[OK] Found {len(jobs)} new jobs! First 3:\n")
        for job in jobs[:3]:
            print(f"  Title    : {job['title']}")
            print(f"  Company  : {job['company']}")
            print(f"  Location : {job['location']}")
            print(f"  Salary   : {job['salary']}")
            print(f"  Exp      : {job['experience']}")
            print(f"  Posted   : {job['posted_time']}")
            print(f"  Link     : {job['apply_link']}")
            print(f"  ID       : {job['job_id']}")
            print()
    else:
        print("\n[NOTE] No new jobs found.")
        print("This is normal if the scraper already ran recently.")
        print("All jobs from this session are already in the database.")
