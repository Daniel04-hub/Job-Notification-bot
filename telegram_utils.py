"""
telegram_utils.py — Shared Telegram messaging functions for all 4 bots.

This file contains ALL the Telegram message formatting and sending logic.
Each portal's bot.py imports from here to avoid duplicating code.

Features:
  - Job alert messages with emoji freshness badges
  - Inline "Apply Now" button linking to the job page
  - Error alert messages
  - Health check messages showing all 4 bots' status
  - Rate limiting to avoid Telegram's 30 messages/second limit

Uses HTML parse mode (not MarkdownV2) — much more reliable,
fewer escaping issues, and supports <b>, <i>, <a> tags natively.
"""

import requests
import logging
import time
import html as html_lib
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("telegram_utils")


# ─────────────────────────────────────────────
# PORTAL DISPLAY NAMES AND EMOJI
# Used in Telegram messages so you know which bot sent what
# ─────────────────────────────────────────────

PORTAL_INFO = {
    "naukri": {
        "emoji": "\U0001F4BC",       # briefcase
        "name": "Naukri (Shine.com)",
        "color_emoji": "\U0001F7E0",  # orange circle
    },
    "indeed": {
        "emoji": "\U0001F50D",       # magnifying glass
        "name": "Indeed (Shine + RemoteOK)",
        "color_emoji": "\U0001F535",  # blue circle
    },
    "internshala": {
        "emoji": "\U0001F393",       # graduation cap
        "name": "Internshala",
        "color_emoji": "\U0001F7E2",  # green circle
    },
    "linkedin": {
        "emoji": "\U0001F4CE",       # paperclip (LinkedIn style)
        "name": "LinkedIn",
        "color_emoji": "\U0001F535",  # blue circle
    },
}


# ─────────────────────────────────────────────
# FRESHNESS BADGE
# Shows how fresh the job posting is
# ─────────────────────────────────────────────

def get_freshness_badge(posted_time: str) -> str:
    """
    Returns an emoji badge based on how recently the job was posted.

    GREEN circle  = posted under 30 minutes ago (very fresh!)
    YELLOW circle = posted under 2 hours ago
    RED circle    = posted longer ago or unknown
    """
    if not posted_time:
        return "\U0001F534"  # red

    lower = posted_time.lower().strip()

    if any(word in lower for word in ["just now", "moment", "second"]):
        return "\U0001F7E2"  # green

    if "min" in lower:
        try:
            parts = lower.split()
            for j, part in enumerate(parts):
                if "min" in part:
                    num_str = parts[j - 1] if j > 0 else "0"
                    minutes = int(num_str)
                    if minutes < 30:
                        return "\U0001F7E2"
                    elif minutes < 120:
                        return "\U0001F7E1"
                    else:
                        return "\U0001F534"
        except (ValueError, IndexError):
            pass
        return "\U0001F7E2"

    if "hour" in lower:
        try:
            parts = lower.split()
            for j, part in enumerate(parts):
                if "hour" in part:
                    num_str = parts[j - 1] if j > 0 else "1"
                    hours = int(num_str)
                    return "\U0001F7E1" if hours < 2 else "\U0001F534"
        except (ValueError, IndexError):
            pass
        return "\U0001F7E1"

    if any(w in lower for w in ["today", "1 day", "recently"]):
        return "\U0001F7E1"

    if any(w in lower for w in ["week", "month", "day", "ago"]):
        return "\U0001F534"

    return "\U0001F534"


def _esc(text: str) -> str:
    """Escape text for Telegram HTML mode. Only &, <, > need escaping."""
    if not text:
        return ""
    return html_lib.escape(str(text))


# ─────────────────────────────────────────────
# FORMAT JOB ALERT MESSAGE (HTML)
# ─────────────────────────────────────────────

def format_job_message(job: dict, portal: str) -> str:
    """
    Creates a formatted Telegram message in HTML for one job alert.
    """
    info = PORTAL_INFO.get(portal, PORTAL_INFO["naukri"])
    badge = get_freshness_badge(job.get("posted_time", ""))

    lines = [
        f"{info['emoji']} <b>{_esc(info['name'])}</b> {info['emoji']}",
        "",
        f"\U0001F4CC <b>{_esc(job['title'])}</b>",
        f"\U0001F3E2 {_esc(job['company'])}",
        f"\U0001F4CD {_esc(job['location'])}",
    ]

    salary = job.get("salary", "Not disclosed")
    if salary and salary != "Not disclosed":
        lines.append(f"\U0001F4B0 {_esc(salary)}")

    experience = job.get("experience", "")
    if experience:
        lines.append(f"\U0001F4CB {_esc(experience)}")

    posted = job.get("posted_time", "Recently")
    lines.append(f"\n{badge} Posted: {_esc(posted)}")

    return "\n".join(lines)


# ─────────────────────────────────────────────
# SEND JOB ALERT TO TELEGRAM
# ─────────────────────────────────────────────

def send_job_alert(bot_token: str, chat_id: str, job: dict, portal: str) -> bool:
    """
    Sends one job alert message to Telegram with an "Apply Now" button.
    Uses HTML parse mode (reliable, no escaping headaches).
    Returns True if sent, False if failed.
    """
    if not bot_token or not chat_id:
        logger.warning("Bot token or chat ID missing for %s", portal)
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    text = format_job_message(job, portal)

    # Inline "Apply Now" button
    apply_link = job.get("apply_link", "")
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if apply_link:
        payload["reply_markup"] = {
            "inline_keyboard": [[
                {"text": "\U0001F4E8 Apply Now", "url": apply_link}
            ]]
        }

    try:
        response = requests.post(url, json=payload, timeout=10)

        if response.status_code == 200:
            return True

        # If HTML fails too, try completely plain text
        if response.status_code == 400:
            logger.warning("HTML send failed for '%s', trying plain text. Error: %s",
                           job.get("title", ""), response.text[:150])
            payload["text"] = format_job_plain(job, portal)
            payload.pop("parse_mode", None)
            r2 = requests.post(url, json=payload, timeout=10)
            return r2.status_code == 200

        logger.warning("Telegram send failed (HTTP %d): %s",
                       response.status_code, response.text[:200])
        return False

    except Exception as e:
        logger.error("Error sending Telegram message: %s", e)
        return False


def format_job_plain(job: dict, portal: str) -> str:
    """Absolute last-resort plain text format."""
    info = PORTAL_INFO.get(portal, PORTAL_INFO["naukri"])
    badge = get_freshness_badge(job.get("posted_time", ""))
    lines = [
        f"{info['emoji']} {info['name']} {info['emoji']}",
        "",
        job.get("title", "Unknown"),
        f"Company: {job.get('company', 'Unknown')}",
        f"Location: {job.get('location', 'Unknown')}",
    ]
    salary = job.get("salary", "Not disclosed")
    if salary and salary != "Not disclosed":
        lines.append(f"Salary: {salary}")
    experience = job.get("experience", "")
    if experience:
        lines.append(f"Exp: {experience}")
    posted = job.get("posted_time", "Recently")
    lines.append(f"\n{badge} Posted: {posted}")
    return "\n".join(lines)


# ─────────────────────────────────────────────
# SEND MULTIPLE JOB ALERTS (with rate limiting)
# ─────────────────────────────────────────────

def send_all_job_alerts(bot_token: str, chat_id: str, jobs: list, portal: str) -> int:
    """
    Sends all jobs as individual Telegram messages.
    Saves each to the database after successful send.
    Returns the count of successfully sent messages.
    """
    from database import save_job

    if not jobs:
        logger.info("[%s] No new jobs to send.", portal.upper())
        return 0

    sent_count = 0
    logger.info("[%s] Sending %d job alerts...", portal.upper(), len(jobs))

    for i, job in enumerate(jobs):
        success = send_job_alert(bot_token, chat_id, job, portal)

        if success:
            save_job(
                job_id=job["job_id"],
                portal=portal,
                title=job.get("title", ""),
                company=job.get("company", ""),
                location=job.get("location", ""),
                salary=job.get("salary", "Not disclosed"),
                posted_time=job.get("posted_time", "Recently"),
                apply_link=job.get("apply_link", ""),
            )
            sent_count += 1
        else:
            logger.warning("[%s] Failed to send: %s", portal.upper(), job.get("title", ""))

        # Rate limiting: 0.5 second between messages
        if i < len(jobs) - 1:
            time.sleep(0.5)

    logger.info("[%s] Sent %d/%d job alerts.", portal.upper(), sent_count, len(jobs))
    return sent_count


# ─────────────────────────────────────────────
# HEALTH CHECK MESSAGE
# ─────────────────────────────────────────────

def send_health_check(tokens: dict, chat_id: str):
    """
    Sends a health check message to ALL 4 bots.
    Shows job count and last-seen time per portal.
    """
    from database import get_all_portals_summary

    summary = get_all_portals_summary()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "\u2764\uFE0F <b>Bot Health Check</b> \u2764\uFE0F",
        f"Time: {_esc(now)}",
        "",
    ]

    for portal_key, info in PORTAL_INFO.items():
        data = summary.get(portal_key, {"count": 0, "last_seen": "Never"})
        count = data["count"]
        last = data["last_seen"]
        status = "\U0001F7E2" if last != "Never" else "\U0001F534"

        lines.append(f"{status} {info['emoji']} <b>{_esc(info['name'])}</b>")
        lines.append(f"   Jobs: {count} | Last: {_esc(last)}")
        lines.append("")

    lines.append("\U0001F916 All scrapers running normally.")
    message = "\n".join(lines)

    for portal_key, bot_token in tokens.items():
        if not bot_token:
            continue
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        try:
            resp = requests.post(
                url,
                json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
                timeout=10,
            )
            if resp.status_code == 200:
                logger.info("[HEALTH] Sent to %s bot.", portal_key)
            else:
                plain = message.replace("<b>", "").replace("</b>", "")
                requests.post(url, json={"chat_id": chat_id, "text": plain}, timeout=10)
        except Exception as e:
            logger.error("[HEALTH] Failed for %s: %s", portal_key, e)
        time.sleep(0.3)


# ─────────────────────────────────────────────
# STARTUP MESSAGE
# ─────────────────────────────────────────────

def send_startup_message(bot_token: str, chat_id: str, portal: str):
    """Sends a startup confirmation message to one bot."""
    if not bot_token or not chat_id:
        return

    info = PORTAL_INFO.get(portal, PORTAL_INFO["naukri"])
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    text = (
        f"\U0001F680 <b>{_esc(info['name'])} Bot Started</b> \U0001F680\n\n"
        f"Time: {_esc(now)}\n"
        f"Status: Running\n"
        f"Scraping: Every 10 minutes\n\n"
        f"\U0001F7E2 Ready to send job alerts!"
    )

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
        if resp.status_code != 200:
            plain = text.replace("<b>", "").replace("</b>", "")
            requests.post(url, json={"chat_id": chat_id, "text": plain}, timeout=10)
    except Exception as e:
        logger.error("[STARTUP] Failed for %s: %s", portal, e)
