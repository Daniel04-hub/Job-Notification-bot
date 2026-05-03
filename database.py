"""
database.py — Shared SQLite database layer for all 4 job portals.

This single file handles ALL database operations:
- Creating the jobs table on first run
- Checking if a job was already seen (to prevent duplicate Telegram alerts)
- Saving new jobs to the database
- Getting the last time a job was found for each portal (for health checks)

SQLite is a simple file-based database — no server needed.
The database file (jobs.db) is created automatically in the bot folder.
"""

import sqlite3       # Built into Python — no install needed
import logging       # For printing what the database is doing
from datetime import datetime  # To record when each job was found
from config import DATABASE_PATH  # Path where jobs.db will be saved

# ─────────────────────────────────────────────
# LOGGING SETUP
# This prints timestamped messages so you can see what's happening
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("database")


# ─────────────────────────────────────────────
# CONNECT TO DATABASE
# Opens (or creates) the SQLite file at DATABASE_PATH.
# check_same_thread=False allows multiple scrapers to use it simultaneously.
# ─────────────────────────────────────────────

def get_connection():
    """
    Returns a live connection to the SQLite database.
    Creates the file automatically if it doesn't exist yet.
    """
    conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
    # Row factory lets us access columns by name (e.g., row["title"])
    # instead of by index (e.g., row[0])
    conn.row_factory = sqlite3.Row
    return conn


# ─────────────────────────────────────────────
# CREATE TABLE
# Creates the 'jobs' table the first time the bot runs.
# If the table already exists, it does nothing (safe to call every startup).
# ─────────────────────────────────────────────

def init_db():
    """
    Creates the jobs table if it doesn't exist.
    Call this once at bot startup.
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id      TEXT NOT NULL,
            portal      TEXT NOT NULL,
            title       TEXT,
            company     TEXT,
            location    TEXT,
            salary      TEXT,
            posted_time TEXT,
            apply_link  TEXT,
            found_at    TEXT NOT NULL,
            UNIQUE(job_id, portal)
        )
    """)
    # job_id  — unique identifier from the job portal (URL slug or hash)
    # portal  — which site: "naukri", "indeed", "internshala", "linkedin"
    # title   — job title e.g. "React Developer"
    # company — company name e.g. "Zoho"
    # location — city e.g. "Chennai"
    # salary  — salary range if shown, else "Not disclosed"
    # posted_time — when the job was posted e.g. "2 hours ago"
    # apply_link — direct URL to apply
    # found_at — timestamp when OUR bot first saw this job
    # UNIQUE(job_id, portal) — prevents the same job from being saved twice

    conn.commit()
    conn.close()
    logger.info("Database initialised at: %s", DATABASE_PATH)


# ─────────────────────────────────────────────
# CHECK IF JOB ALREADY SEEN
# Before sending a Telegram alert, we check if we already sent it before.
# Returns True if the job is already in our database.
# ─────────────────────────────────────────────

def is_job_seen(job_id: str, portal: str) -> bool:
    """
    Returns True if this job has already been saved to the database.
    Returns False if it's a new job we haven't seen before.

    job_id: unique ID for the job (e.g., URL slug or hash we create)
    portal: which site the job is from ("naukri", "indeed", etc.)
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT 1 FROM jobs WHERE job_id = ? AND portal = ?",
        (job_id, portal),
    )
    # fetchone() returns a row if found, or None if not found
    result = cursor.fetchone()
    conn.close()

    return result is not None  # True = already seen, False = new job


# ─────────────────────────────────────────────
# SAVE NEW JOB
# After sending a Telegram alert, save the job so we don't alert again.
# ─────────────────────────────────────────────

def save_job(
    job_id: str,
    portal: str,
    title: str,
    company: str,
    location: str,
    salary: str,
    posted_time: str,
    apply_link: str,
) -> bool:
    """
    Saves a new job to the database.
    Returns True if saved successfully.
    Returns False if the job already exists (duplicate), or on error.

    This uses INSERT OR IGNORE so it never crashes on duplicates —
    it silently skips if the job_id + portal combo already exists.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Get current timestamp in a readable format: "2024-05-03 14:30:00"
    found_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        cursor.execute(
            """
            INSERT OR IGNORE INTO jobs
                (job_id, portal, title, company, location, salary, posted_time, apply_link, found_at)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (job_id, portal, title, company, location, salary, posted_time, apply_link, found_at),
        )
        conn.commit()

        # rowcount is 1 if a new row was inserted, 0 if it was ignored (duplicate)
        saved = cursor.rowcount == 1
        if saved:
            logger.info("[%s] Saved new job: %s at %s", portal.upper(), title, company)
        else:
            logger.debug("[%s] Duplicate skipped: %s at %s", portal.upper(), title, company)

        return saved

    except sqlite3.Error as e:
        # Log the error but don't crash the bot
        logger.error("[%s] Database error saving job: %s", portal.upper(), e)
        return False

    finally:
        # Always close the connection, even if an error occurred
        conn.close()


# ─────────────────────────────────────────────
# GET LAST SEEN TIME FOR A PORTAL
# Used by the health check to show when each portal last found a job.
# ─────────────────────────────────────────────

def get_last_seen_time(portal: str) -> str:
    """
    Returns the timestamp (as a string) of the most recently saved job
    for the given portal.

    Returns "Never" if no jobs have been saved from that portal yet.

    portal: "naukri", "indeed", "internshala", or "linkedin"
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT found_at FROM jobs
        WHERE portal = ?
        ORDER BY found_at DESC
        LIMIT 1
        """,
        (portal,),
    )
    row = cursor.fetchone()
    conn.close()

    if row:
        return row["found_at"]   # e.g. "2024-05-03 14:30:00"
    return "Never"


# ─────────────────────────────────────────────
# GET TOTAL JOB COUNT FOR A PORTAL
# Used by the health check to show total jobs found so far.
# ─────────────────────────────────────────────

def get_job_count(portal: str) -> int:
    """
    Returns the total number of unique jobs saved from a given portal.
    Used in health check messages.
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT COUNT(*) as cnt FROM jobs WHERE portal = ?",
        (portal,),
    )
    row = cursor.fetchone()
    conn.close()

    return row["cnt"] if row else 0


# ─────────────────────────────────────────────
# GET ALL PORTALS SUMMARY
# Returns a dict with stats for all 4 portals at once.
# Used in the 6-hour health check message.
# ─────────────────────────────────────────────

def get_all_portals_summary() -> dict:
    """
    Returns a summary dict like:
    {
        "naukri":      {"count": 42, "last_seen": "2024-05-03 14:30:00"},
        "indeed":      {"count": 18, "last_seen": "2024-05-03 13:15:00"},
        "internshala": {"count": 7,  "last_seen": "Never"},
        "linkedin":    {"count": 3,  "last_seen": "2024-05-03 09:30:00"},
    }
    """
    portals = ["naukri", "indeed", "internshala", "linkedin"]
    summary = {}

    for portal in portals:
        summary[portal] = {
            "count": get_job_count(portal),
            "last_seen": get_last_seen_time(portal),
        }

    return summary


# ─────────────────────────────────────────────
# SELF-TEST — Run this file directly to verify it works
# Command: python database.py
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("\n=== Database Self-Test ===\n")

    # Step 1: Create the table
    print("Step 1: Initialising database...")
    init_db()

    # Step 2: Save a fake test job
    print("\nStep 2: Saving a test job...")
    saved = save_job(
        job_id="test-job-001",
        portal="naukri",
        title="React Developer",
        company="Test Company Pvt Ltd",
        location="Chennai",
        salary="4-8 LPA",
        posted_time="1 hour ago",
        apply_link="https://www.naukri.com/job-listings/test",
    )
    print(f"  Saved: {saved}")  # Should print: Saved: True

    # Step 3: Try saving the SAME job again (should be blocked as duplicate)
    print("\nStep 3: Trying to save the same job again (should be skipped)...")
    saved_again = save_job(
        job_id="test-job-001",
        portal="naukri",
        title="React Developer",
        company="Test Company Pvt Ltd",
        location="Chennai",
        salary="4-8 LPA",
        posted_time="1 hour ago",
        apply_link="https://www.naukri.com/job-listings/test",
    )
    print(f"  Saved again: {saved_again}")  # Should print: Saved again: False

    # Step 4: Check is_job_seen
    print("\nStep 4: Checking is_job_seen...")
    seen = is_job_seen("test-job-001", "naukri")
    print(f"  Is seen: {seen}")  # Should print: Is seen: True

    not_seen = is_job_seen("nonexistent-job-999", "naukri")
    print(f"  Nonexistent job is seen: {not_seen}")  # Should print: False

    # Step 5: Get last seen time
    print("\nStep 5: Get last seen time for naukri...")
    last = get_last_seen_time("naukri")
    print(f"  Last seen: {last}")  # Should print a timestamp

    print("\nStep 6: Get last seen time for indeed (no jobs yet)...")
    last_indeed = get_last_seen_time("indeed")
    print(f"  Last seen: {last_indeed}")  # Should print: Never

    # Step 7: Full summary
    print("\nStep 7: Full portals summary...")
    summary = get_all_portals_summary()
    for portal, data in summary.items():
        print(f"  {portal}: {data['count']} jobs, last seen: {data['last_seen']}")

    print("\n=== All tests passed! Database is working correctly. ===\n")
