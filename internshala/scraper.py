"""
internshala/scraper.py — Scraper for Internshala.com

Internshala is India's largest internship and fresher jobs platform.
This scraper targets TWO sections:
  1. Internships — web dev, Python, React internships in Chennai
  2. Fresher Jobs — entry-level developer jobs in Chennai

What this scraper does:
  1. Fetches internship and fresher job listing pages from Internshala
  2. Extracts title, company, location, stipend/salary, apply link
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

# Add the parent folder to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    REQUEST_TIMEOUT,
    INTERNSHALA_BOT_TOKEN,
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
logger = logging.getLogger("internshala.scraper")

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

PORTAL_NAME = "internshala"

# Internshala search URLs — both internships AND fresher jobs
# Each tuple: (label, url)
SEARCH_URLS = [
    # ── INTERNSHIPS ──
    ("Web Dev Internships",
     "https://internshala.com/internships/web-development-internship-in-chennai/"),
    ("Python Internships",
     "https://internshala.com/internships/python-internship-in-chennai/"),
    ("React Internships",
     "https://internshala.com/internships/react-internship-in-chennai/"),
    ("JavaScript Internships",
     "https://internshala.com/internships/javascript-internship-in-chennai/"),
    ("Full Stack Internships",
     "https://internshala.com/internships/full-stack-development-internship-in-chennai/"),

    # ── FRESHER JOBS ──
    ("Web Dev Fresher Jobs",
     "https://internshala.com/fresher-jobs/web-development-jobs-in-chennai/"),
    ("Python Fresher Jobs",
     "https://internshala.com/fresher-jobs/python-jobs-in-chennai/"),
    ("React Fresher Jobs",
     "https://internshala.com/fresher-jobs/react-jobs-in-chennai/"),
]

# Headers — no Brotli to avoid decompression issues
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
    """Sends error alert to Telegram via InternshalaJobsBot."""
    if not INTERNSHALA_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Cannot send error alert -- bot token or chat ID missing.")
        return

    url = f"https://api.telegram.org/bot{INTERNSHALA_BOT_TOKEN}/sendMessage"
    text = (
        "!! Internshala Scraper Error !!\n\n"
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
# Uses the Internshala listing ID from the HTML attribute
# ─────────────────────────────────────────────

def make_job_id(card) -> str:
    """
    Extracts the unique internship/job ID from the card's HTML attributes.
    Internshala gives each listing an 'internshipid' attribute.
    Falls back to hashing the data-href URL.
    """
    # Primary: use the internshipid attribute
    # <div ... internshipid="3115684" ...>
    iid = card.get("internshipid", "").strip()
    if iid:
        return f"internshala_{iid}"

    # Fallback: hash the data-href URL
    href = card.get("data-href", "")
    if href:
        return "internshala_" + hashlib.md5(href.encode()).hexdigest()

    # Last resort: hash the card text
    return "internshala_" + hashlib.md5(card.get_text().encode()).hexdigest()


# ─────────────────────────────────────────────
# PARSE ONE JOB/INTERNSHIP CARD
# ─────────────────────────────────────────────

def parse_card(card) -> dict:
    """
    Extracts job/internship data from one Internshala card.
    Returns None if the card data is too incomplete.

    Internshala card HTML structure:
    <div class="individual_internship" internshipid="3115684" data-href="/internship/detail/...">
      <h2 class="job-internship-name">
        <a class="job-title-href" href="/internship/detail/...">Web Development</a>
      </h2>
      <p class="company-name">TSTEPS PRIVATE LIMITED</p>
      <p class="row-1-item locations"><span><a>Chennai</a></span></p>
      <span class="desktop-cta">X,XXX - X,XXX /month</span>
    </div>
    """
    try:
        # ── TITLE ──
        title_el = card.select_one("a.job-title-href")
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title:
            return None

        # ── APPLY LINK ──
        href = title_el.get("href", "")
        if href and not href.startswith("http"):
            apply_link = "https://internshala.com" + href
        elif href:
            apply_link = href
        else:
            apply_link = "https://internshala.com/"

        # ── COMPANY ──
        company_el = card.select_one("p.company-name")
        company = company_el.get_text(strip=True) if company_el else "Unknown Company"

        # ── LOCATION ──
        # Location is inside: <p class="row-1-item locations"><span><a>Chennai</a></span></p>
        loc_el = card.select_one("p.locations")
        if loc_el:
            # Get all city names from the location paragraph
            location_links = loc_el.select("a")
            if location_links:
                location = ", ".join(a.get_text(strip=True) for a in location_links if a.get_text(strip=True))
            else:
                location = loc_el.get_text(strip=True)
        else:
            location = "Chennai"

        # Clean up location — remove extra whitespace
        location = " ".join(location.split())
        if not location:
            location = "Chennai"

        # ── SALARY / STIPEND ──
        # Internshala shows stipend in a span with class "desktop-cta"
        # or in a div with "stipend" text
        salary = "Not disclosed"
        stipend_el = card.select_one("span.desktop-cta")
        if stipend_el:
            salary = stipend_el.get_text(strip=True)

        # Also check for salary in row-1-item salary class
        if salary == "Not disclosed":
            salary_el = card.select_one("div.row-1-item.stipend_container")
            if salary_el:
                salary = salary_el.get_text(strip=True)
                # Clean up: remove extra text like "Competitive salary"
                salary = " ".join(salary.split())

        # ── DURATION ──
        # Internshala shows internship duration
        duration_el = card.select_one("div.row-1-item.duration")
        duration = duration_el.get_text(strip=True) if duration_el else ""

        # ── EMPLOYMENT TYPE ──
        # "internship" or "job" — from the card's attribute
        emp_type = card.get("employment_type", "internship")
        type_label = "Internship" if emp_type == "internship" else "Fresher Job"

        # ── POSTED TIME ──
        # Internshala doesn't always show posted time on search page
        # Use "Recently" as default
        posted_time = "Recently"
        # Check for "X days ago" type text
        posted_el = card.select_one("div.status-container span")
        if posted_el:
            posted_text = posted_el.get_text(strip=True)
            if "ago" in posted_text.lower() or "day" in posted_text.lower():
                posted_time = posted_text

        # ── JOB ID ──
        job_id = make_job_id(card)

        return {
            "job_id": job_id,
            "title": f"{title} ({type_label})",
            "company": company,
            "location": location,
            "salary": salary if salary else "Not disclosed",
            "experience": duration if duration else "Fresher / Entry Level",
            "posted_time": posted_time,
            "apply_link": apply_link,
        }

    except Exception as e:
        logger.warning("Failed to parse Internshala card: %s", e)
        return None


# ─────────────────────────────────────────────
# SCRAPE ONE URL
# ─────────────────────────────────────────────

def scrape_url(label: str, url: str) -> list:
    """
    Fetches one Internshala search page and parses all cards.
    Returns list of new (unseen) job dicts.
    """
    try:
        logger.info("Fetching: %s -> %s", label, url)

        response = requests.get(url, headers=SCRAPER_HEADERS, timeout=REQUEST_TIMEOUT)

        if response.status_code == 403:
            raise Exception(f"Internshala blocked (HTTP 403) for '{label}'.")
        if response.status_code == 429:
            raise Exception(f"Rate limit hit (HTTP 429) for '{label}'.")
        if response.status_code != 200:
            raise Exception(f"Internshala returned HTTP {response.status_code} for '{label}'.")

        soup = BeautifulSoup(response.text, "lxml")

        # Find all internship/job cards
        cards = soup.select("div.individual_internship")

        if not cards:
            logger.info("No cards found for '%s'.", label)
            return []

        logger.info("Found %d cards for '%s'.", len(cards), label)

        new_jobs = []
        for card in cards:
            parsed = parse_card(card)
            if parsed and not is_job_seen(parsed["job_id"], PORTAL_NAME):
                new_jobs.append(parsed)

        logger.info("New unseen jobs for '%s': %d", label, len(new_jobs))
        return new_jobs

    except requests.exceptions.ConnectionError:
        raise Exception(f"Cannot connect to Internshala for '{label}'.")
    except requests.exceptions.Timeout:
        raise Exception(f"Internshala timed out for '{label}'.")


# ─────────────────────────────────────────────
# MAIN SCRAPE FUNCTION
# Called by main.py every 10 minutes
# ─────────────────────────────────────────────

def run_scraper() -> list:
    """
    Main entry point. Scrapes all Internshala URLs and returns new jobs.

    - Loops through both internship and fresher job URLs
    - Adds random 2-5 second delay between requests
    - Catches errors per-URL so one failure doesn't stop others
    - Sends Telegram error alert if ALL URLs fail
    """
    logger.info("=== Internshala scraper started ===")
    init_db()

    all_new_jobs = []
    errors = []

    for i, (label, url) in enumerate(SEARCH_URLS):
        try:
            new_jobs = scrape_url(label, url)
            all_new_jobs.extend(new_jobs)
        except Exception as e:
            error_msg = str(e)
            logger.error("Error for '%s': %s", label, error_msg)
            errors.append(f"'{label}': {error_msg}")

        # Random delay between requests
        if i < len(SEARCH_URLS) - 1:
            delay = random.uniform(2, 5)
            logger.info("Waiting %.1f seconds...", delay)
            time.sleep(delay)

    # If ALL URLs failed, send error alert
    if errors and len(errors) == len(SEARCH_URLS):
        combined = "All Internshala searches failed:\n" + "\n".join(errors)
        logger.error(combined)
        send_error_alert(combined)
    elif errors:
        logger.warning("Some searches failed: %s", "; ".join(errors))

    logger.info("=== Internshala scraper finished. New jobs: %d ===", len(all_new_jobs))
    return all_new_jobs


# ─────────────────────────────────────────────
# SELF-TEST
# Command: cd job-alert-bot && python internshala/scraper.py
# ─────────────────────────────────────────────

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    print("\n=== Internshala Scraper Self-Test ===\n")

    jobs = run_scraper()

    if jobs:
        print(f"\n[OK] Found {len(jobs)} new jobs/internships! First 3:\n")
        for job in jobs[:3]:
            print(f"  Title    : {job['title']}")
            print(f"  Company  : {job['company']}")
            print(f"  Location : {job['location']}")
            print(f"  Salary   : {job['salary']}")
            print(f"  Duration : {job['experience']}")
            print(f"  Posted   : {job['posted_time']}")
            print(f"  Link     : {job['apply_link']}")
            print(f"  ID       : {job['job_id']}")
            print()
    else:
        print("\n[NOTE] No new jobs found.")
        print("This is normal if the scraper already ran recently.")
