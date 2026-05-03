"""
indeed/scraper.py — Scraper for the Indeed bot channel

IMPORTANT NOTE:
Indeed.com blocks ALL non-browser requests with mandatory CAPTCHA (HTTP 403).
This scraper uses TWO sources instead to cover the same job market:

  1. Shine.com — Indian job portal (local Chennai jobs)
     Uses different keyword slugs to minimize overlap with the Naukri scraper.
     e.g. "react-js", "python-django", "mern-stack"

  2. RemoteOK API — Free public API (remote tech jobs)
     Returns JSON directly, no scraping needed.
     Covers remote React, Python, Node.js opportunities.

What this scraper does:
  1. Fetches local Chennai jobs from Shine.com (different search terms)
  2. Fetches remote tech jobs from RemoteOK API
  3. Checks the database — skips jobs already seen
  4. Returns new jobs as a list of dictionaries
  5. Sends Telegram error alert if anything fails
"""

import requests       # For making HTTP requests
import hashlib        # For creating unique job IDs
import logging        # For printing what the scraper is doing
import time           # For adding delays between requests
import random         # For randomising delay length
import sys
import os
from bs4 import BeautifulSoup

# Add the parent folder (job-alert-bot/) to the Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    JOB_LOCATION,         # "Chennai"
    REQUEST_TIMEOUT,      # 15 seconds max per request
    INDEED_BOT_TOKEN,     # For sending error alerts via IndeedJobsBot
    TELEGRAM_CHAT_ID,
)
from database import is_job_seen, save_job, init_db

# ─────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("indeed.scraper")

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

PORTAL_NAME = "indeed"

# Shine.com search URL — uses DIFFERENT keyword slugs than the Naukri scraper
# to minimize overlap and give you more unique job results
SHINE_SEARCH_URL = "https://www.shine.com/job-search/{keyword}-jobs-in-{location}/"

# Keywords specific to the Indeed scraper — different from Naukri's keywords
# These use more specific search terms to find different job listings
INDEED_SHINE_KEYWORDS = [
    "react-js",          # More specific than just "react"
    "python-django",     # Python web dev roles
    "mern-stack",        # MongoDB + Express + React + Node
    "frontend",          # Frontend-focused roles
    "backend",           # Backend-focused roles
]

# RemoteOK free API — returns JSON, no auth needed
REMOTEOK_API_URL = "https://remoteok.com/api"

# Custom headers without Brotli (same reason as Naukri scraper)
SCRAPER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}


# ─────────────────────────────────────────────
# SEND TELEGRAM ERROR ALERT
# ─────────────────────────────────────────────

def send_error_alert(error_message: str):
    """
    Sends a plain error message to Telegram via the IndeedJobsBot.
    """
    if not INDEED_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Cannot send error alert -- bot token or chat ID missing.")
        return

    url = f"https://api.telegram.org/bot{INDEED_BOT_TOKEN}/sendMessage"
    text = (
        "!! Indeed Scraper Error !!\n\n"
        f"{error_message}\n\n"
        "The scraper will retry in 10 minutes."
    )

    try:
        response = requests.post(
            url,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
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
# ─────────────────────────────────────────────

def make_job_id_shine(apply_link: str, title: str, company: str) -> str:
    """Creates a unique ID from a Shine.com job URL or title+company hash."""
    if apply_link and "/" in apply_link:
        parts = apply_link.rstrip("/").split("/")
        if parts and parts[-1].isdigit():
            return f"indeed_shine_{parts[-1]}"
    key = f"{title}-{company}"
    return "indeed_shine_" + hashlib.md5(key.encode()).hexdigest()


def make_job_id_remoteok(job_data: dict) -> str:
    """Creates a unique ID from a RemoteOK API response."""
    rok_id = str(job_data.get("id", "")).strip()
    if rok_id:
        return f"indeed_rok_{rok_id}"
    key = f"{job_data.get('position','')}-{job_data.get('company','')}"
    return "indeed_rok_" + hashlib.md5(key.encode()).hexdigest()


# ─────────────────────────────────────────────
# PARSE SHINE.COM JOB CARD
# Same structure as Naukri scraper but different portal name
# ─────────────────────────────────────────────

def parse_shine_card(card) -> dict:
    """Extracts job data from one Shine.com card. Returns None if incomplete."""
    try:
        title_el = card.select_one("h3 a")
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title:
            return None

        apply_link = title_el.get("href", "")
        if apply_link and not apply_link.startswith("http"):
            apply_link = "https://www.shine.com" + apply_link

        company_el = card.select_one("span[class*='jdTruncationCompany']")
        company = company_el.get_text(strip=True) if company_el else "Unknown Company"

        exp_el = card.select_one("span[class*='bigCardCenterListExp']")
        experience = exp_el.get_text(strip=True) if exp_el else ""

        loc_el = card.select_one("div[class*='bigCardLocation']")
        if loc_el:
            location_text = loc_el.get_text(strip=True)
            location = location_text.split("+")[0].strip().rstrip(",") if "+" in location_text else location_text
        else:
            location = "Chennai"

        salary_el = card.select_one("span[class*='salary']") or card.select_one("span[class*='Salary']")
        salary = salary_el.get_text(strip=True) if salary_el else "Not disclosed"

        posted_el = card.select_one("span[class*='postedData']")
        posted_time = posted_el.get_text(strip=True).replace("posted", "").strip() if posted_el else "Recently"

        job_id = make_job_id_shine(apply_link, title, company)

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
        logger.warning("Failed to parse Shine card: %s", e)
        return None


# ─────────────────────────────────────────────
# SCRAPE SHINE.COM (LOCAL CHENNAI JOBS)
# ─────────────────────────────────────────────

def scrape_shine_keyword(keyword: str) -> list:
    """Fetches jobs for one keyword from Shine.com. Returns list of new job dicts."""
    url = SHINE_SEARCH_URL.format(keyword=keyword, location=JOB_LOCATION.lower())

    try:
        logger.info("Fetching Shine jobs: keyword='%s', URL='%s'", keyword, url)

        response = requests.get(url, headers=SCRAPER_HEADERS, timeout=REQUEST_TIMEOUT)

        if response.status_code == 403:
            raise Exception(f"Shine.com blocked (HTTP 403) for keyword '{keyword}'.")
        if response.status_code == 429:
            raise Exception(f"Rate limit hit (HTTP 429) for keyword '{keyword}'.")
        if response.status_code != 200:
            raise Exception(f"Shine.com returned HTTP {response.status_code} for '{keyword}'.")

        soup = BeautifulSoup(response.text, "lxml")
        cards = soup.select("div.jdbigCard")

        if not cards:
            logger.info("No Shine cards found for keyword '%s'.", keyword)
            return []

        logger.info("Found %d Shine cards for keyword '%s'.", len(cards), keyword)

        new_jobs = []
        for card in cards:
            parsed = parse_shine_card(card)
            if parsed and not is_job_seen(parsed["job_id"], PORTAL_NAME):
                new_jobs.append(parsed)

        logger.info("New unseen Shine jobs for '%s': %d", keyword, len(new_jobs))
        return new_jobs

    except requests.exceptions.ConnectionError:
        raise Exception(f"Cannot connect to Shine.com for keyword '{keyword}'.")
    except requests.exceptions.Timeout:
        raise Exception(f"Shine.com timed out for keyword '{keyword}'.")


# ─────────────────────────────────────────────
# SCRAPE REMOTEOK API (REMOTE TECH JOBS)
# Free JSON API — no auth, no scraping needed
# ─────────────────────────────────────────────

# Keywords to look for in RemoteOK results
REMOTE_FILTER_KEYWORDS = ["react", "python", "javascript", "node", "full stack", "fullstack", "frontend", "backend"]

def scrape_remoteok() -> list:
    """
    Fetches remote tech jobs from RemoteOK's free API.
    Filters for React, Python, JavaScript, Node.js, Full Stack roles.
    Returns list of new job dicts.
    """
    try:
        logger.info("Fetching RemoteOK API...")

        # RemoteOK requires a proper User-Agent or returns 403
        api_headers = {
            "User-Agent": "JobAlertBot/1.0 (https://github.com/job-alert-bot)",
            "Accept": "application/json",
        }

        response = requests.get(REMOTEOK_API_URL, headers=api_headers, timeout=REQUEST_TIMEOUT)

        if response.status_code != 200:
            raise Exception(f"RemoteOK API returned HTTP {response.status_code}.")

        data = response.json()

        # First item is often a "legal" disclaimer — skip it
        jobs = [item for item in data if isinstance(item, dict) and item.get("position")]

        logger.info("RemoteOK returned %d total jobs.", len(jobs))

        # Filter for our keywords
        new_jobs = []
        for job in jobs:
            position = job.get("position", "").lower()
            tags = " ".join(job.get("tags", [])).lower()
            combined = position + " " + tags

            # Check if any of our keywords match
            if not any(kw in combined for kw in REMOTE_FILTER_KEYWORDS):
                continue

            job_id = make_job_id_remoteok(job)

            if is_job_seen(job_id, PORTAL_NAME):
                continue

            # Extract salary if available
            salary_min = job.get("salary_min", "")
            salary_max = job.get("salary_max", "")
            if salary_min and salary_max:
                salary = f"${salary_min:,} - ${salary_max:,}"
            elif salary_min:
                salary = f"${salary_min:,}+"
            else:
                salary = "Not disclosed"

            # Extract posted time
            date_str = job.get("date", "")
            posted_time = date_str.split("T")[0] if date_str else "Recently"

            apply_link = job.get("url", "")
            if not apply_link:
                apply_link = f"https://remoteok.com/remote-jobs/{job.get('slug', '')}"

            new_jobs.append({
                "job_id": job_id,
                "title": job.get("position", "Unknown Role"),
                "company": job.get("company", "Unknown Company"),
                "location": job.get("location", "Remote"),
                "salary": salary,
                "experience": "",
                "posted_time": posted_time,
                "apply_link": apply_link,
            })

        logger.info("New unseen RemoteOK jobs: %d", len(new_jobs))
        return new_jobs

    except requests.exceptions.ConnectionError:
        raise Exception("Cannot connect to RemoteOK API.")
    except requests.exceptions.Timeout:
        raise Exception("RemoteOK API timed out.")
    except ValueError:
        raise Exception("RemoteOK returned invalid JSON.")


# ─────────────────────────────────────────────
# MAIN SCRAPE FUNCTION
# Called by main.py every 10 minutes
# ─────────────────────────────────────────────

def run_scraper() -> list:
    """
    Main entry point. Scrapes Shine.com and RemoteOK, returns all new jobs.

    - Loops through INDEED_SHINE_KEYWORDS for local Chennai jobs
    - Calls RemoteOK API for remote tech jobs
    - Adds random delays between requests
    - Sends Telegram error alert if everything fails
    """
    logger.info("=== Indeed scraper started ===")
    init_db()

    all_new_jobs = []
    errors = []

    # ── Part 1: Shine.com local jobs ──
    for i, keyword in enumerate(INDEED_SHINE_KEYWORDS):
        try:
            new_jobs = scrape_shine_keyword(keyword)
            all_new_jobs.extend(new_jobs)
        except Exception as e:
            error_msg = str(e)
            logger.error("Shine error for '%s': %s", keyword, error_msg)
            errors.append(f"Shine '{keyword}': {error_msg}")

        # Random delay between keywords
        if i < len(INDEED_SHINE_KEYWORDS) - 1:
            delay = random.uniform(2, 5)
            logger.info("Waiting %.1f seconds...", delay)
            time.sleep(delay)

    # ── Part 2: RemoteOK remote jobs ──
    try:
        # Add delay before RemoteOK call
        time.sleep(random.uniform(1, 3))
        remote_jobs = scrape_remoteok()
        all_new_jobs.extend(remote_jobs)
    except Exception as e:
        error_msg = str(e)
        logger.error("RemoteOK error: %s", error_msg)
        errors.append(f"RemoteOK: {error_msg}")

    # If ALL sources failed, send alert
    total_sources = len(INDEED_SHINE_KEYWORDS) + 1  # +1 for RemoteOK
    if errors and len(errors) == total_sources:
        combined = "All Indeed sources failed:\n" + "\n".join(errors)
        logger.error(combined)
        send_error_alert(combined)
    elif errors:
        logger.warning("Some sources failed: %s", "; ".join(errors))

    logger.info("=== Indeed scraper finished. New jobs: %d ===", len(all_new_jobs))
    return all_new_jobs


# ─────────────────────────────────────────────
# SELF-TEST
# Command: cd job-alert-bot && python indeed/scraper.py
# ─────────────────────────────────────────────

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    print("\n=== Indeed Scraper Self-Test ===\n")

    jobs = run_scraper()

    if jobs:
        print(f"\n[OK] Found {len(jobs)} new jobs! First 3:\n")
        for job in jobs[:3]:
            print(f"  Title    : {job['title']}")
            print(f"  Company  : {job['company']}")
            print(f"  Location : {job['location']}")
            print(f"  Salary   : {job['salary']}")
            print(f"  Posted   : {job['posted_time']}")
            print(f"  Link     : {job['apply_link']}")
            print(f"  ID       : {job['job_id']}")
            print()
    else:
        print("\n[NOTE] No new jobs found.")
        print("This is normal if the scraper already ran recently.")
