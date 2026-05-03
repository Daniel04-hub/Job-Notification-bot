"""
linkedin/scraper.py — LinkedIn job scraper via Apify API

LinkedIn blocks ALL direct scraping. This scraper uses Apify.com —
a cloud scraping platform that runs a headless browser for you.

How it works:
  1. Calls the Apify "LinkedIn Jobs Scraper" actor via their API
  2. Waits for the actor run to finish (usually 1-3 minutes)
  3. Downloads the scraped job data as JSON
  4. Filters for our keywords (React, Python, etc.) in Chennai
  5. Checks the database — skips jobs already seen
  6. Returns new jobs as a list of dictionaries

Schedule: Runs at 9:30 AM and 2:30 PM daily only (not every 10 min)
because Apify free tier has limited compute credits.

Apify free tier gives you $5/month of credits.
Each LinkedIn scrape run costs ~$0.10-0.25, so 2 runs/day is fine.
"""

import logging
import hashlib
import sys
import os
import time

# Add the parent folder to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests
from config import (
    APIFY_API_TOKEN,
    JOB_KEYWORDS,
    JOB_LOCATION,
    LINKEDIN_BOT_TOKEN,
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
logger = logging.getLogger("linkedin.scraper")

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

PORTAL_NAME = "linkedin"

# Apify actor ID for the LinkedIn Jobs Scraper
# This is a community-maintained actor on Apify Store
# https://apify.com/bebity/linkedin-jobs-scraper
ACTOR_ID = "bebity/linkedin-jobs-scraper"

# Maximum time (seconds) to wait for the Apify run to finish
# LinkedIn scrapes usually take 1-3 minutes
MAX_WAIT_SECONDS = 300  # 5 minutes

# How often to check if the Apify run is done
POLL_INTERVAL_SECONDS = 10

# Apify API base URL
APIFY_API_BASE = "https://api.apify.com/v2"


# ─────────────────────────────────────────────
# SEND TELEGRAM ERROR ALERT
# ─────────────────────────────────────────────

def send_error_alert(error_message: str):
    """Sends error alert to Telegram via LinkedInJobsBot."""
    if not LINKEDIN_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Cannot send error alert -- bot token or chat ID missing.")
        return

    url = f"https://api.telegram.org/bot{LINKEDIN_BOT_TOKEN}/sendMessage"
    text = (
        "!! LinkedIn Scraper Error !!\n\n"
        f"{error_message}\n\n"
        "The scraper will retry at the next scheduled time."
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

def make_job_id(job_data: dict) -> str:
    """
    Creates a unique ID from LinkedIn job data.
    Uses the LinkedIn job URL or ID if available.
    """
    # Try to get job ID from URL
    job_url = job_data.get("link", "") or job_data.get("url", "") or ""
    if "linkedin.com" in job_url and "/view/" in job_url:
        # URL like: https://www.linkedin.com/jobs/view/1234567890
        parts = job_url.rstrip("/").split("/")
        for part in reversed(parts):
            if part.isdigit():
                return f"linkedin_{part}"

    # Try direct ID field
    lid = str(job_data.get("id", "") or job_data.get("jobId", "")).strip()
    if lid and lid != "0":
        return f"linkedin_{lid}"

    # Fallback: hash title + company
    key = f"{job_data.get('title','')}-{job_data.get('company','')}"
    return "linkedin_" + hashlib.md5(key.encode()).hexdigest()


# ─────────────────────────────────────────────
# BUILD APIFY ACTOR INPUT
# Configures what the LinkedIn scraper should search for
# ─────────────────────────────────────────────

def build_actor_input() -> dict:
    """
    Builds the input configuration for the Apify LinkedIn Jobs Scraper.
    Searches for each keyword in our location.
    """
    # Build search URLs for LinkedIn job search
    # LinkedIn search URL format: https://www.linkedin.com/jobs/search/?keywords=React&location=Chennai
    search_urls = []
    for keyword in JOB_KEYWORDS:
        search_url = (
            f"https://www.linkedin.com/jobs/search/"
            f"?keywords={keyword.replace(' ', '%20')}"
            f"&location={JOB_LOCATION}"
            f"&sortBy=DD"  # DD = sort by date (most recent first)
            f"&f_TPR=r86400"  # Posted in last 24 hours
        )
        search_urls.append(search_url)

    return {
        "startUrls": search_urls,
        "maxItems": 50,  # Max 50 jobs total to save Apify credits
        "proxy": {
            "useApifyProxy": True,
            "apifyProxyGroups": ["RESIDENTIAL"],
        },
    }


# ─────────────────────────────────────────────
# START APIFY ACTOR RUN
# ─────────────────────────────────────────────

def start_actor_run() -> str:
    """
    Starts the Apify LinkedIn Jobs Scraper actor.
    Returns the run ID if successful.
    Raises Exception on failure.
    """
    if not APIFY_API_TOKEN:
        raise Exception("APIFY_API_TOKEN is not set. Cannot run LinkedIn scraper.")

    url = f"{APIFY_API_BASE}/acts/{ACTOR_ID}/runs"
    headers = {
        "Authorization": f"Bearer {APIFY_API_TOKEN}",
        "Content-Type": "application/json",
    }
    actor_input = build_actor_input()

    logger.info("Starting Apify actor: %s", ACTOR_ID)
    logger.info("Search URLs: %d keywords in %s", len(JOB_KEYWORDS), JOB_LOCATION)

    try:
        response = requests.post(
            url,
            headers=headers,
            json=actor_input,
            timeout=30,
        )

        if response.status_code == 402:
            raise Exception(
                "Apify credits exhausted! "
                "Your free tier credits have run out for this month. "
                "Credits reset on the 1st of each month."
            )

        if response.status_code == 401:
            raise Exception(
                "Apify API token is invalid! "
                "Check APIFY_API_TOKEN in your .env file."
            )

        if response.status_code not in (200, 201):
            raise Exception(
                f"Apify API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        data = response.json()
        run_id = data.get("data", {}).get("id", "")

        if not run_id:
            raise Exception(f"Apify did not return a run ID. Response: {data}")

        logger.info("Apify run started. Run ID: %s", run_id)
        return run_id

    except requests.exceptions.ConnectionError:
        raise Exception("Cannot connect to Apify API. Check your internet.")
    except requests.exceptions.Timeout:
        raise Exception("Apify API request timed out after 30 seconds.")


# ─────────────────────────────────────────────
# WAIT FOR ACTOR RUN TO FINISH
# ─────────────────────────────────────────────

def wait_for_run(run_id: str) -> str:
    """
    Polls the Apify API until the actor run finishes.
    Returns the final status: "SUCCEEDED", "FAILED", "TIMED-OUT", etc.
    """
    url = f"{APIFY_API_BASE}/actor-runs/{run_id}"
    headers = {"Authorization": f"Bearer {APIFY_API_TOKEN}"}

    elapsed = 0
    while elapsed < MAX_WAIT_SECONDS:
        try:
            response = requests.get(url, headers=headers, timeout=15)
            if response.status_code != 200:
                logger.warning("Apify status check returned HTTP %d", response.status_code)
                time.sleep(POLL_INTERVAL_SECONDS)
                elapsed += POLL_INTERVAL_SECONDS
                continue

            data = response.json()
            status = data.get("data", {}).get("status", "UNKNOWN")

            if status in ("SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"):
                logger.info("Apify run finished with status: %s", status)
                return status

            logger.info("Apify run status: %s (elapsed: %ds)", status, elapsed)

        except Exception as e:
            logger.warning("Error checking Apify run status: %s", e)

        time.sleep(POLL_INTERVAL_SECONDS)
        elapsed += POLL_INTERVAL_SECONDS

    logger.warning("Apify run did not finish within %d seconds.", MAX_WAIT_SECONDS)
    return "TIMED-OUT"


# ─────────────────────────────────────────────
# DOWNLOAD RESULTS FROM APIFY
# ─────────────────────────────────────────────

def download_results(run_id: str) -> list:
    """
    Downloads the scraped job data from the Apify dataset.
    Returns a list of raw job dicts.
    """
    url = f"{APIFY_API_BASE}/actor-runs/{run_id}/dataset/items"
    headers = {"Authorization": f"Bearer {APIFY_API_TOKEN}"}
    params = {"format": "json"}

    try:
        response = requests.get(url, headers=headers, params=params, timeout=30)

        if response.status_code != 200:
            raise Exception(f"Failed to download Apify results: HTTP {response.status_code}")

        data = response.json()

        if not isinstance(data, list):
            raise Exception(f"Apify returned unexpected format: {type(data)}")

        logger.info("Downloaded %d raw jobs from Apify.", len(data))
        return data

    except requests.exceptions.Timeout:
        raise Exception("Timed out downloading Apify results.")
    except ValueError:
        raise Exception("Apify returned invalid JSON in results.")


# ─────────────────────────────────────────────
# PARSE APIFY JOB DATA
# Converts raw Apify output into our standard job format
# ─────────────────────────────────────────────

def parse_apify_job(job_data: dict) -> dict:
    """
    Takes one raw job dict from Apify's LinkedIn scraper output
    and returns a clean dict in our standard format.
    Returns None if the data is unusable.
    """
    try:
        title = (
            job_data.get("title", "")
            or job_data.get("position", "")
            or ""
        ).strip()

        company = (
            job_data.get("company", "")
            or job_data.get("companyName", "")
            or ""
        ).strip()

        if not title or not company:
            return None

        location = (
            job_data.get("location", "")
            or job_data.get("place", "")
            or "Not specified"
        ).strip()

        salary = (
            job_data.get("salary", "")
            or job_data.get("salaryRange", "")
            or "Not disclosed"
        ).strip()
        if not salary:
            salary = "Not disclosed"

        posted_time = (
            job_data.get("postedTime", "")
            or job_data.get("publishedAt", "")
            or job_data.get("date", "")
            or "Recently"
        ).strip()
        if not posted_time:
            posted_time = "Recently"

        apply_link = (
            job_data.get("link", "")
            or job_data.get("url", "")
            or job_data.get("applyLink", "")
            or ""
        ).strip()
        if not apply_link:
            apply_link = "https://www.linkedin.com/jobs/"

        job_id = make_job_id(job_data)

        # Check if this job matches our keywords
        combined_text = f"{title} {company}".lower()
        keyword_match = any(
            kw.lower() in combined_text
            for kw in JOB_KEYWORDS
        )
        if not keyword_match:
            return None

        return {
            "job_id": job_id,
            "title": title,
            "company": company,
            "location": location,
            "salary": salary,
            "experience": "",
            "posted_time": posted_time,
            "apply_link": apply_link,
        }

    except Exception as e:
        logger.warning("Failed to parse Apify job: %s", e)
        return None


# ─────────────────────────────────────────────
# MAIN SCRAPE FUNCTION
# Called by main.py at 9:30 AM and 2:30 PM daily
# ─────────────────────────────────────────────

def run_scraper() -> list:
    """
    Main entry point for the LinkedIn scraper.

    Steps:
      1. Start an Apify actor run
      2. Wait for it to finish (polling every 10 seconds)
      3. Download the results
      4. Parse and filter jobs
      5. Return new (unseen) jobs

    Sends Telegram error alert on any failure.
    """
    logger.info("=== LinkedIn scraper started ===")
    init_db()

    try:
        # Step 1: Start the actor run
        run_id = start_actor_run()

        # Step 2: Wait for it to finish
        status = wait_for_run(run_id)

        if status != "SUCCEEDED":
            raise Exception(
                f"Apify run did not succeed. Status: {status}. "
                f"Run ID: {run_id}. "
                "Check https://console.apify.com/actors/runs for details."
            )

        # Step 3: Download results
        raw_jobs = download_results(run_id)

        if not raw_jobs:
            logger.info("Apify returned 0 jobs. This may be normal if no new listings.")
            return []

        # Step 4: Parse and filter
        new_jobs = []
        for raw_job in raw_jobs:
            parsed = parse_apify_job(raw_job)
            if parsed and not is_job_seen(parsed["job_id"], PORTAL_NAME):
                new_jobs.append(parsed)

        logger.info("=== LinkedIn scraper finished. New jobs: %d ===", len(new_jobs))
        return new_jobs

    except Exception as e:
        error_msg = str(e)
        logger.error("LinkedIn scraper failed: %s", error_msg)
        send_error_alert(error_msg)
        return []


# ─────────────────────────────────────────────
# SELF-TEST
# Command: cd job-alert-bot && python linkedin/scraper.py
#
# WARNING: Running this will use your Apify credits!
# Each run costs ~$0.10-0.25. Only test when needed.
# ─────────────────────────────────────────────

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    print("\n=== LinkedIn Scraper Self-Test ===")
    print("[WARNING] This will consume Apify credits!")
    print("Press Ctrl+C within 5 seconds to cancel...\n")

    try:
        time.sleep(5)
    except KeyboardInterrupt:
        print("\nCancelled. No credits used.")
        sys.exit(0)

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
        print("\n[NOTE] No new jobs found (or Apify returned 0 results).")
        print("Check Apify console for run details: https://console.apify.com/actors/runs")
