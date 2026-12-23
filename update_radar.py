#!/usr/bin/env python3
"""
RADAR v1.6.1 — Real-time Atlas of Dates, Agendas & Regions (Live Updater)
Independent community tool. Not affiliated with, endorsed by, or sponsored
by the SANS Institute. Uses public SANS training listings.
--------------------------------------------------------------
Self-contained: discovers every upcoming SANS training event and summit, both
in-person and standalone Live Online-only events,
directly from sans.org (the same live events index that powers the
sans.org/cyber-security-training-events listing), then scrapes each official
event page, course pages (for verified CTF flags), and instructor profile pages
to build sans_events_data.json and update the embedded dataset inside
index.html. No CSV or other input file is needed: put this script and
index.html in the same folder and run it.
Requires Python 3.8+ and a writable extracted folder. An update keeps the
previous HTML and JSON as .bak files. A failed scrape leaves both untouched.

Usage:
  python3 update_radar.py              # Scrape sans.org & update JSON + HTML
  python3 update_radar.py --check      # Check the target without changing it
  python3 update_radar.py --open       # Open the actual file after success
  python3 update_radar.py --html "radar_v1.6.1.html"
  python3 update_radar.py --serve      # Start the local helper on 127.0.0.1:8765
                                            # (prints a one-time token for the Update dialog)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import hmac
import html as html_lib
import http.server
import json
import math
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from contextlib import ExitStack
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
EVENTS_INDEX_URL = "https://www.sans.org/marketing-web-api/algolia"
EVENTS_INDEX_NAME = "event_single_displayDateTimestamp_asc"
SANS_BASE = "https://www.sans.org"
JSON_OUT = BASE_DIR / "sans_events_data.json"
HTML_OUT = BASE_DIR / "index.html"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

DATA_START_MARKER = "/*__SANS_DATA_START__*/"
DATA_END_MARKER = "/*__SANS_DATA_END__*/"

CITY_COORDS = {
    ("Abu Dhabi, United Arab Emirates", "United Arab Emirates"): (24.4539, 54.3773),
    ("Alexandria, VA", "United States"): (38.8048, -77.0469),
    ("Amsterdam, Netherlands", "Netherlands"): (52.3676, 4.9041),
    ("Austin, TX", "United States"): (30.2672, -97.7431),
    ("Baltimore, MD", "United States"): (39.2862, -76.6203),
    ("Barcelona, Spain", "Spain"): (41.3874, 2.1686),
    ("Bethesda, MD", "United States"): (38.9897, -77.0947),
    ("Boston, MA", "United States"): (42.3519, -71.0694),
    ("Canberra, Australia", "Australia"): (-35.2809, 149.1300),
    ("Cape Town, South Africa", "South Africa"): (-33.9249, 18.4241),
    ("Chicago, IL", "United States"): (41.8917, -87.6200),
    ("Copenhagen, Denmark", "Denmark"): (55.6761, 12.5683),
    ("Denver, CO", "United States"): (39.7441, -104.9915),
    ("Doha, Qatar", "Qatar"): (25.2854, 51.5310),
    ("Dubai, United Arab Emirates", "United Arab Emirates"): (25.2048, 55.2708),
    ("Dublin, Ireland", "Ireland"): (53.3498, -6.2603),
    ("Estoril, Portugal", "Portugal"): (38.7057, -9.3977),
    ("Frankfurt, Germany", "Germany"): (50.1109, 8.6821),
    ("Las Vegas, NV", "United States"): (36.1147, -115.1728),
    ("London, United Kingdom", "United Kingdom"): (51.5072, -0.1276),
    ("Madrid, Spain", "Spain"): (40.4168, -3.7038),
    ("Melbourne, Australia", "Australia"): (-37.8136, 144.9631),
    ("Nashville, TN", "United States"): (36.1489, -86.8091),
    ("New York City, NY", "United States"): (40.7505, -73.9735),
    ("Orlando, FL", "United States"): (28.4255, -81.4693),
    ("Oslo, Norway", "Norway"): (59.9139, 10.7522),
    ("Paris, France", "France"): (48.8566, 2.3522),
    ("Perth, Australia", "Australia"): (-31.9505, 115.8605),
    ("Prague, Czech Republic", "Czech Republic"): (50.0755, 14.4378),
    ("Riyadh, Saudi Arabia", "Saudi Arabia"): (24.7136, 46.6753),
    ("Rockville, MD", "United States"): (39.0604, -77.1257),
    ("Rome, Italy", "Italy"): (41.9028, 12.4964),
    ("San Antonio, TX", "United States"): (29.4232, -98.4879),
    ("San Diego, CA", "United States"): (32.7056, -117.1636),
    ("Seattle, WA", "United States"): (47.6126, -122.3338),
    ("Singapore", "Singapore"): (1.3521, 103.8198),
    ("Tokyo, Japan", "Japan"): (35.6762, 139.6503),
    ("Virginia Beach, VA", "United States"): (36.8529, -75.9780),
    ("Washington, DC", "United States"): (38.8985, -77.0265),
}

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _is_bot_challenge(text: str) -> bool:
    return len(text) < 5000 and ("_Incapsula_Resource" in text or "Incapsula incident" in text or "Request unsuccessful" in text)


# The updater reads public SANS data and, only for an unmapped city, Nominatim.
# Instructor headshots are links for the browser, never a fetch target here.
_SANS_HOSTS = {"www.sans.org", "sans.org"}
_IMAGE_HOSTS = _SANS_HOSTS | {"images.contentstack.io"}
_GEOCODER_HOSTS = {"nominatim.openstreetmap.org"}


def _source_url(value: str, hosts: set[str], label: str) -> None:
    if isinstance(value, str) and not re.search(r"[\s\x00-\x1f\x7f\\]", value):
        parts = urllib.parse.urlsplit(value)
        if (parts.scheme == "https" and parts.hostname in hosts
                and parts.netloc.lower() in {parts.hostname, parts.hostname + ":443"}):
            return
    raise ValueError(f"Unapproved or malformed HTTPS URL for {label}.")


class _SourceRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _source_url(newurl, self.hosts, "redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_source(req: urllib.request.Request, timeout: int, hosts=_SANS_HOSTS):
    _source_url(req.full_url, hosts, "data request")
    opener = urllib.request.build_opener(_SourceRedirect(hosts))
    return opener.open(req, timeout=timeout)


def fetch_url(url: str, timeout: int = 20, retries: int = 4) -> str:
    """GET a sans.org page, retrying with backoff if the site's bot protection returns a challenge page."""
    _source_url(url, _SANS_HOSTS, "SANS page")
    last = ""
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with _open_source(req, timeout) as resp:
                text = resp.read().decode("utf-8")
        except Exception:
            if attempt >= retries:
                raise
            time.sleep(2.0 * (attempt + 1))
            continue
        if not _is_bot_challenge(text):
            return text
        last = text
        time.sleep(3.0 * (attempt + 1))
    raise RuntimeError(f"sans.org bot protection blocked {url} after {retries + 1} attempts")


def clean_text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_lib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


TBD_INSTRUCTOR_LABEL = "Instructor TBD"
_TBD_NAME_RE = re.compile(
    r"(?:instructor\s+)?(?:tbd|tba|tbc)|to be (?:announced|determined|confirmed)|coming soon|staff", re.I)


def is_tbd_instructor(name: object) -> bool:
    """Same rule as isTbdInstructor() in index.html: blank names and placeholders are not instructors."""
    text = " ".join(str(name or "").split())
    return not text or bool(_TBD_NAME_RE.fullmatch(text))


def first_possible_today() -> datetime.date:
    """Keep an event until its last published calendar day has ended worldwide."""
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-12))).date()


def map_level(raw_level: str, course_code: str) -> tuple[str, str]:
    rl = (raw_level or "").strip()
    rl_low = rl.lower()
    if rl:
        if "new to cyber" in rl_low or "foundation" in rl_low or "beginner" in rl_low:
            return ("Beginner", f"SANS: {rl}")
        if "essential" in rl_low:
            return ("Essentials", f"SANS: {rl}")
        if "intermediate" in rl_low or "special" in rl_low:
            return ("Intermediate", f"SANS: {rl}")
        if "advanced" in rl_low:
            return ("Advanced", f"SANS: {rl}")
        if "expert" in rl_low:
            return ("Expert", f"SANS: {rl}")
        if "leader" in rl_low or "manage" in rl_low or "exec" in rl_low:
            return ("Leadership", f"SANS: {rl}")
        return (rl, f"SANS: {rl}")
    m = re.search(r"([A-Z]+)(\d{3})", course_code.upper())
    if m:
        prefix, num = m.group(1), int(m.group(2))
        if prefix in ("LDR", "MGT"):
            return ("Leadership", "Course number (LDR/MGT)")
        if num < 400:
            return ("Beginner", f"Course number ({num})")
        if num < 500:
            return ("Essentials", f"Course number ({num})")
        if num < 600:
            return ("Intermediate", f"Course number ({num})")
        if num < 700:
            return ("Advanced", f"Course number ({num})")
        return ("Expert", f"Course number ({num})")
    return ("General", "Default")


def normalize_photo_url(url: str) -> str:
    if not url:
        return ""
    url = html_lib.unescape(url)
    if "images.contentstack.io" in url:
        base = url.split("?")[0]
        return f"{base}?width=256&quality=80&format=webp"
    return url


BREAK_WORD_RE = re.compile(r"\bbreaks?\b", re.I)
NOT_BREAK_WORD_RE = re.compile(r"\b(?:breakouts?|breaking|jailbreaks?|breakthroughs?|break-?throughs?|tie-?break(?:er)?s?)\b", re.I)


def is_break_entry(title: str) -> bool:
    """
    True for pure break entries in a SANS schedule, e.g. "Break: Lunch",
    "Break: Morning Coffee and Tea Service", "Morning Break and Networking",
    "Networking break", "Afternoon Break", "Lunch Break", "AM/PM Break".
    Keeps real sessions whose titles merely contain break-like words
    ("Breakout", "Breaking News", "Jailbreak") and keeps Breakfasts,
    Lunch and Learns, luncheons and receptions.
    """
    tl = (title or "").strip().lower()
    if not tl:
        return False
    if re.match(r"^breaks?\s*[:\-\u2013]", tl):
        return True
    probe = NOT_BREAK_WORD_RE.sub(" ", tl)
    probe = probe.replace("breakfast", " ")
    return bool(BREAK_WORD_RE.search(probe))


def classify_schedule_item(title: str, raw_type: str) -> str | None:
    """
    Classify a schedule card into a concise special-event category.
    Returns None for routine coffee/lunch breaks and plain registration check-ins.
    """
    t = title.strip()
    tl = t.lower()
    # Skip routine recurring breaks and plain check-in
    if re.match(r"^break\s*:", tl):
        return None
    if tl in ("event check-in", "early event check-in", "check-in", "registration", "morning coffee", "lunch", "afternoon break", "morning break"):
        return None
    if is_break_entry(title):
        return None

    if "netwars" in tl:
        return "NetWars"
    if "keynote" in tl:
        return "Keynote"
    if "sans@night" in tl or "sans @ night" in tl:
        return "SANS@Night"
    if "breakfast" in tl:
        return "Breakfast"
    if any(k in tl for k in ("reception", "luncheon", "social", "happy hour", "networking", "mixer", "dinner", "party")):
        return "Reception"
    if any(k in tl for k in ("expo", "vendor", "solutions")):
        return "Expo"
    if any(k in tl for k in ("special event", "lunch and learn", "workshop", "advisor", "headshot", "community", "panel", "coin")):
        return "Special"
    if raw_type:
        return raw_type
    return "Talk"


def parse_schedule(html: str) -> tuple[list[dict], list[str]]:
    """
    Extract structured day-by-day special events schedule from the streamed
    schedule-block__lister-bar Suspense block on sans.org event pages.
    Returns (schedule_days, netwars_names).
    """
    idx = html.find("schedule-block__lister-bar")
    if idx == -1:
        return [], []
    end_idx = html.find("</div><script>$RC", idx)
    chunk = html[idx:end_idx] if end_idx != -1 else html[idx : idx + 320000]

    days = re.findall(r'<option value="\d+"[^>]*>([^<]+)</option>', chunk[:5000])
    panels = re.split(r'role="tabpanel"[^>]*>', chunk)[1:]

    if "schedule-card__title" in chunk and (not days or len(panels) < len(days)):
        raise ValueError("The schedule is incomplete. Its days and session panels do not match.")
    schedule_days = []
    netwars_set = []

    for day_label, panel in zip(days, panels):
        cards = re.split(r'<div class="c-grid c-schedule-card\b', panel)[1:]
        items = []
        seen_day_items = set()
        for card in cards:
            tm = re.search(r'schedule-card__title[^>]*>(.*?)</h3>', card, re.S)
            ty = re.search(r'schedule-card__event-type[^>]*>(.*?)</span>', card, re.S)
            ti = re.search(r'schedule-card__time[^>]*>(.*?)</small>', card, re.S)
            title = clean_text(tm.group(1)) if tm else ""
            raw_type = clean_text(ty.group(1)) if ty else ""
            time_s = clean_text(ti.group(1)) if ti else ""
            if not title:
                continue
            cat = classify_schedule_item(title, raw_type)
            if not cat:
                continue
            dedup_key = (time_s, title.lower())
            if dedup_key in seen_day_items:
                continue
            seen_day_items.add(dedup_key)

            # Preserve the source timezone with the session.
            items.append({
                "time": time_s,
                "title": title,
                "category": cat,
            })

            if cat == "NetWars":
                # Clean tournament name like "Tournament: Core NetWars" -> "Core NetWars"
                nw_name = re.sub(r"^Tournament:\s*", "", title, flags=re.I).strip()
                if nw_name not in netwars_set:
                    netwars_set.append(nw_name)

        if items:
            dl = clean_text(day_label)
            dow = dl.split()[0] if dl else ""
            schedule_days.append({
                "day": dl,
                "dow": dow,
                "items": items,
            })

    return schedule_days, netwars_set


COMMUNITY_NIGHT_RE = re.compile(r"\bcommunit(?:y|ies)\s+(?:night|nights|talk|talks)\b", re.I)


def detect_community_nights(page_html: str, schedule_days: list[dict]) -> list[dict]:
    """
    Find Community Nights / Community Talks listed by SANS for an event.
    Primary source: schedule items whose title says "Community Night(s)" or "Community Talk(s)".
    Fallback: if the schedule lists none, check the visible page text (scripts/styles removed)
    for an explicit "Community Night" / "Community Talk" mention (e.g. FAQ or highlights).
    The generic "Social and Community Events" highlight label is NOT a Community Night.
    """
    found: list[dict] = []
    seen = set()
    for day in schedule_days or []:
        for it in day.get("items", []):
            if COMMUNITY_NIGHT_RE.search(it.get("title", "")):
                key = (day.get("day", ""), it["title"].lower())
                if key in seen:
                    continue
                seen.add(key)
                found.append({"day": day.get("day", ""), "time": it.get("time", ""), "title": it["title"]})
    if not found and page_html:
        body = re.sub(r"<script\b[^>]*>.*?<\/script>", " ", page_html, flags=re.S | re.I)
        body = re.sub(r"<style\b[^>]*>.*?</style>", " ", body, flags=re.S | re.I)
        text = clean_text(body)
        for m in COMMUNITY_NIGHT_RE.finditer(text):
            snippet = text[max(0, m.start() - 40): m.end() + 60].strip()
            if ("", snippet.lower()) in seen:
                continue
            seen.add(("", snippet.lower()))
            found.append({"day": "", "time": "", "title": snippet})
    return found


# Schedule, instructors and registration options belong to an individual course
# offering. A hybrid event can include some entirely virtual courses.
_COURSE_DATE_RE = re.compile(
    r"\b(starts?|ends?)\s*(?:date)?\s*:?\s*(?:on\s+)?"
    r"(?:(\d{1,2})\s+([a-z]{3,9})\.?|([a-z]{3,9})\.?\s+(\d{1,2})),?\s+(\d{4})\b"
    r"(?:\s+(?:at\s+)?(\d{1,2}:\d{2}\s*(?:am|pm)?"
    r"(?:\s+(?-i:[A-Z]{2,6})(?:[+-]\d{1,2}(?::\d{2})?)?\b)?))?", re.I
)


def _course_dates(text: str) -> dict:
    dates = {"start": "", "end": "", "start_time": ""}
    for m in _COURSE_DATE_RE.finditer(text):
        kind, d1, mon1, mon2, d2, year, clock = m.groups()
        key = "start" if kind.lower().startswith("start") else "end"
        month = MONTH_MAP.get((mon1 or mon2)[:3].lower())
        if month:
            try:
                value = datetime.date(int(year), month, int(d1 or d2)).isoformat()
            except ValueError:
                continue
            dates[key] = value
            if key == "start" and clock:
                dates["start_time"] = clock.strip()
    return dates


def _course_stream_parts(html: str) -> dict:
    """React can stream an instructor or start time separately from the card."""
    refs = {segment: boundary for boundary, segment in re.findall(
        r"""\$RC\(\s*["'](B:[\w-]+)["']\s*,\s*["'](S:[\w-]+)["']""", html)}
    # Newer sans.org pages stream instructor and start-time fragments with
    # $RS("S:x","P:x") into <template id="P:x"> placeholders inside the card.
    refs.update({segment: placeholder for segment, placeholder in re.findall(
        r"""\$RS\(\s*["'](S:[\w-]+)["']\s*,\s*["'](P:[\w-]+)["']""", html)})
    parts = {}
    if refs:
        for m in re.finditer(r"""<div\b[^>]*\bid=["'](S:[\w-]+)["'][^>]*>""", html):
            boundary = refs.get(m.group(1))
            if not boundary:
                continue
            # Only substitute small fragments mapped by an explicit boundary ID.
            end = html.find("</div><script", m.end(), m.end() + 16384)
            if end != -1:
                body = html[m.end():end]
                if "<script" not in body and ("/profiles/" in body or "Starts" in body or "Ends" in body):
                    parts[boundary] = body
    return parts


class _CourseCard(HTMLParser):
    """Read visible fields and controls from a single wide course card."""

    fields = {"course-card__label-code": "code", "course-card__title": "title",
              "course-card__header-skill-level": "raw_level",
              "course-card__label-focus-area": "focus_area"}
    details = {"sealcheck-certification": "cert", "calendar": "duration",
               "training": "cpes", "instructors": "instructors"}

    def __init__(self, card: str):
        super().__init__()
        self.values = dict.fromkeys(("code", "title", "raw_level", "focus_area",
                                    "cert", "duration", "cpes", "course_url"), "")
        self.people = {}
        self.modes = set()
        self.structured_dates = {}
        self.words = []
        self.stack = []
        self.detail = ""
        self.feed(card)
        self.close()
        text = " ".join(" ".join(self.words).split())
        if not self.modes:
            # A disabled registration option can be a span instead of a link.
            register = re.search(r"\blog in to register\s*:\s*(.{1,90})", text, re.I)
            if register:
                self._read_modes(register.group(1))
        dates = _course_dates(text)
        for field, value in self.structured_dates.items():
            if not dates[field]:
                dates[field] = value
        # Duration is instructional days, not necessarily consecutive calendar days.
        if not dates["start"] or dates["end"] < dates["start"]:
            dates["end"] = ""
        self.values.update(dates)

    def _read_modes(self, label):
        if re.search(r"\bin[\s\u2010-\u2015-]+person\b", label, re.I):
            self.modes.add("in_person")
        if re.search(r"\b(?:virtual|live[\s-]+online)\b", label, re.I):
            self.modes.add("virtual")

    def handle_starttag(self, tag, attrs):
        a = {key: value or "" for key, value in attrs}
        classes = a.get("class", "").split()
        if tag == "article":
            self.values["code"] = a.get("id", "").strip()
        prop = a.get("itemprop", "").lower()
        if prop in ("startdate", "enddate"):
            value = (a.get("datetime") or a.get("content", ""))[:10]
            try:
                self.structured_dates[prop[:-4]] = datetime.date.fromisoformat(value).isoformat()
            except ValueError:
                pass
        if tag == "li":
            self.detail = ""
        href = a.get("href") or a.get("xlink:href", "")
        icon = href.rsplit("#", 1)[-1]
        if icon in self.details:
            self.detail = self.details[icon]
        if tag in ("script", "style", "a", "button", "li", "span", "h3", "div", "time"):
            self.stack.append((tag, classes, a, len(self.words)))

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] in ("script", "style"):
            return
        if data.strip():
            self.words.append(data.strip())

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            return
        _, classes, a, start = self.stack.pop()
        key = next((self.fields[c] for c in classes if c in self.fields), "")
        if not key and tag not in ("a", "button", "li"):
            return
        text = " ".join(" ".join(self.words[start:]).split())
        if key and text:
            self.values[key] = text
        if tag == "li" and self.detail:
            if self.detail == "instructors":
                if not self.people and text.lower() != "n/a" and not is_tbd_instructor(text):
                    for name in (part.strip() for part in text.split(",")):
                        if name and not is_tbd_instructor(name):
                            self.people[name] = ""
            elif not self.values[self.detail]:
                self.values[self.detail] = text
            self.detail = ""
        if tag in ("a", "button"):
            href = a.get("href", "")
            if href.startswith(SANS_BASE + "/"):
                href = href[len(SANS_BASE):]
            if href.startswith("/profiles/") and text:
                self.people[text] = SANS_BASE + href
            elif href.startswith("/cyber-security-courses/"):
                self.values["course_url"] = SANS_BASE + href
            else:
                # Only course registration controls can establish delivery.
                # Titles, page-wide badges and event marketing are not evidence.
                for label in (text, a.get("aria-label", ""), a.get("title", "")):
                    self._read_modes(label)


def parse_event_page(html: str) -> tuple[list[dict], dict[str, str], list[dict], list[str]]:
    """Extract distinct offerings, featured instructor photos and special events."""
    page_photos = {}
    for m in re.finditer(r'<img\s+alt="([^"]+)"[^>]*class="person-card-small__image"[^>]*src="([^"]+)"', html):
        name = html_lib.unescape(m.group(1)).strip()
        src = normalize_photo_url(m.group(2))
        if name and src:
            page_photos[name] = src

    parts = _course_stream_parts(html)
    courses = {}
    card_re = r"""<article\b[^>]*\bclass=["'][^"']*\bcourse-card--is-wide\b[^"']*["'][^>]*>.*?</article>"""
    for match in re.finditer(card_re, html, re.S):
        raw = match.group()
        if parts:
            raw = re.sub(r"""<template\b[^>]*\bid=["']([BP]:[\w-]+)["'][^>]*></template>""",
                         lambda m: parts.get(m.group(1), ""), raw)
        card = _CourseCard(raw)
        c = card.values
        if not c["code"]:
            raise ValueError("SANS returned a course offering without an identifier")
        c["title"] = c["title"] or c["code"]
        c["level"], c["level_source"] = map_level(c["raw_level"], c["code"])
        c["has_ctf"] = False
        c["instructors"] = [
            {"name": name, "profile_url": href, "photo": page_photos.get(name, "")}
            for name, href in (card.people or {TBD_INSTRUCTOR_LABEL: ""}).items()
        ]
        key = (c["code"], c["start"], c["end"], c["start_time"], tuple(sorted(card.people)))
        # Desktop/mobile duplicates may carry separate registration controls.
        if key in courses:
            prior = courses[key]
            if prior["delivery"] != "unknown":
                card.modes.add(prior["delivery"])
            c = prior
        c["delivery"] = "hybrid" if len(card.modes) > 1 else next(iter(card.modes), "unknown")
        courses[key] = c

    schedule_days, netwars_names = parse_schedule(html)
    return list(courses.values()), page_photos, schedule_days, netwars_names


def _course_sessions(body: str) -> dict:
    """Read dated class days only within the registration row for a specific event.

    Some course pages stream a placeholder instead. Never match by list position
    or use the neighboring event's dates when a row has no populated schedule.
    """
    links = list(re.finditer(
        r"""<a\b[^>]*\bhref\s*=\s*["'](?:https://www\.sans\.org)?(/cyber-security-training-events/[^"'?#]+)(?:[?#][^"']*)?["'][^>]*>""",
        body, re.I))
    day_re = re.compile(
        r"\b(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4}),\s*(\d{1,2}:\d{2})\s*([AP]M)"
        r"\s*[-–—]\s*\d{1,2}:\d{2}\s*[AP]M\s*\(([^()]{1,15})\)", re.I)
    sessions = {}
    for i, link in enumerate(links):
        limit = links[i + 1].start() if i + 1 < len(links) else len(body)
        text = clean_text(body[link.end():min(limit, link.end() + 30000)])
        row = re.search(r"\bDate\s*&\s*Time\b(.{1,3000}?)\bCourse price\b", text, re.I)
        if not row or "Location & instructor" in row[1]:
            continue
        days = []
        for day, mon, year, clock, meridiem, zone in day_re.findall(row[1]):
            try:
                date = datetime.date(int(year), MONTH_MAP[mon[:3].lower()], int(day))
            except (KeyError, ValueError):
                days = []
                break
            days.append((date.isoformat(), f"{clock.lstrip('0')} {meridiem.upper()} {zone}"))
        if days and days == sorted(set(days)):
            url = SANS_BASE + link[1].rstrip("/")
            sessions.setdefault(url, set()).add((days[0][0], days[-1][0], days[0][1], len(days)))
    return sessions


def _apply_course_session(c: dict, row: dict, sessions: dict, prior_ends: dict) -> None:
    """Reconcile a single class without borrowing a different section's dates."""
    duration = re.fullmatch(r"(\d+)\s+days?", c.get("duration", ""), re.I)
    start, clock = c.get("start"), c.get("start_time")
    if c.get("end") or not duration:
        return
    url = row["url"].rstrip("/")
    matches = [(a, b, t) for a, b, t, size in sessions.get(url, ())
               if int(duration[1]) == size and (not start or start == a)
               and (not clock or clock.lower().lstrip("0") == t.lower().lstrip("0"))
               and (start or row["start"] <= a <= row["end"])]
    if len(matches) == 1:
        c["start"], c["end"], c["start_time"] = matches[0]
    elif not matches and start:
        prior = prior_ends.get((url, c["code"], start, clock, c["duration"]))
        if prior:
            c["end"] = prior
            c["end_from_previous"] = True


def scrape_course_ctf(code: str, course_url: str, sessions: dict | None = None) -> bool | None:
    """
    Check SANS's official course page body (excluding <script>/<style> tags)
    for explicit Capture the Flag / CTF mentions. None means the check failed.
    """
    if not course_url:
        return None
    try:
        chtml = fetch_url(course_url, timeout=18)
    except Exception:
        return None
    # Strip scripts & styles so Next.js global i18n bundles never cause false positives
    body = re.sub(r"<script\b[^>]*>.*?<\/script>", " ", chtml, flags=re.S | re.I)
    body = re.sub(r"<style\b[^>]*>.*?</style>", " ", body, flags=re.S | re.I)
    # Also strip header/footer nav
    main_m = re.search(r"<main\b[^>]*>(.*?)</main>", body, flags=re.S | re.I)
    target = main_m.group(1) if main_m else body
    if sessions is not None:
        sessions.update(_course_sessions(target))
    text = clean_text(target)
    if not text or _is_bot_challenge(chtml):
        return None
    return bool(re.search(r"\b(?:capture\s+the\s+flag|CTF)\b", text, re.I))


def scrape_profile_photo(name: str, profile_url: str) -> str:
    if not profile_url:
        return ""
    try:
        phtml = fetch_url(profile_url, timeout=15)
    except Exception:
        return ""
    for m in re.finditer(r'<img\s+[^>]*>', phtml):
        tag = m.group(0)
        if "images.contentstack.io" not in tag:
            continue
        if "course-card__image" in tag or "logo" in tag.lower():
            continue
        alt_m = re.search(r'alt="([^"]*)"', tag)
        alt = html_lib.unescape(alt_m.group(1)).strip() if alt_m else ""
        if (alt and name.lower().split()[-1] in alt.lower()) or 'sizes="214px' in tag:
            src_m = re.search(r'src="([^"]+)"', tag)
            if src_m:
                return normalize_photo_url(src_m.group(1))
            ss_m = re.search(r'srcSet="([^"\s]+)', tag)
            if ss_m:
                return normalize_photo_url(ss_m.group(1))
    return ""


# ---------------------------------------------------------------------------
# Event discovery (no CSV): live sans.org events index + each event page hero
# ---------------------------------------------------------------------------

def post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": SANS_BASE,
            "Referer": SANS_BASE + "/cyber-security-training-events/",
        },
        method="POST",
    )
    with _open_source(req, timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _format_list(formats) -> list[str]:
    if isinstance(formats, str):
        formats = [formats]
    return [str(f).lower() for f in (formats or [])]


def is_radar_event(formats) -> bool:
    """In-person, hybrid (In-Person + Live Online) and standalone Live Online events are included.
    OnDemand-only or untagged listings are not scheduled events and are skipped."""
    fl = _format_list(formats)
    return any(("in-person" in f or "in person" in f or "hybrid" in f or "live online" in f or "live-online" in f) for f in fl)


def is_live_online_only(formats) -> bool:
    fl = _format_list(formats)
    if not fl:
        return False
    has_in_person = any("in-person" in f or "in person" in f or "hybrid" in f for f in fl)
    has_live = any("live online" in f or "live-online" in f for f in fl)
    return has_live and not has_in_person


def discover_event_hits(verbose: bool = True) -> list[dict]:
    """Return every upcoming in-person or Live Online event/summit from the live sans.org events index."""
    hits: list[dict] = []
    page = 0
    expected_pages = expected_hits = None
    seen_batches = set()
    seen_record_ids = set()
    while True:
        payload = {"requests": [{"indexName": EVENTS_INDEX_NAME,
                                 "params": {"hitsPerPage": 200, "page": page, "query": ""}}]}
        data = None
        for attempt in range(5):
            try:
                data = post_json(EVENTS_INDEX_URL, payload)
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(3.0 * (attempt + 1))
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
            raise RuntimeError(f"Invalid events index response on page {page + 1}.")
        res = results[0]
        batch, nb_pages, nb_hits = res.get("hits"), res.get("nbPages"), res.get("nbHits")
        if (res.get("error") or not isinstance(batch, list) or not batch
                or not all(isinstance(hit, dict) for hit in batch)
                or type(nb_pages) is not int or nb_pages <= page
                or res.get("page", page) != page
                or (nb_hits is not None and (type(nb_hits) is not int or nb_hits < 1))):
            raise RuntimeError(f"Empty, incomplete or invalid events index page {page + 1}.")
        if not page:
            expected_pages, expected_hits = nb_pages, nb_hits
        elif (nb_pages, nb_hits) != (expected_pages, expected_hits):
            raise RuntimeError("The events index changed during pagination. Please retry.")
        signature = tuple(str(h.get("objectID") or h.get("url")) for h in batch)
        if signature in seen_batches:
            raise RuntimeError(f"Repeated events index page {page + 1}.")
        seen_batches.add(signature)
        record_ids = {h["objectID"] for h in batch if h.get("objectID")}
        if seen_record_ids & record_ids:
            raise RuntimeError("The same index records appeared on multiple pages. Please retry.")
        seen_record_ids.update(record_ids)
        hits.extend(batch)
        page += 1
        if page == expected_pages:
            break
    if expected_hits is not None and len(hits) != expected_hits:
        raise RuntimeError(f"Incomplete index: received {len(hits)} of {expected_hits} listings.")

    today = first_possible_today()
    seen = set()
    out = []
    for h in hits:
        formats = h.get("trainingFormats") or []
        if isinstance(formats, str):
            formats = [formats]
        if not is_radar_event(formats):
            continue
        url = (h.get("url") or "").strip()
        if not url or not (h.get("title") or "").strip():
            raise RuntimeError("An event index listing is missing its title or URL.")
        start_raw = (h.get("startDate") or h.get("displayDate") or "")[:10]
        end_raw = (h.get("endDate") or "")[:10]
        try:
            if end_raw and datetime.date.fromisoformat(end_raw) < today:
                continue  # already finished
            datetime.date.fromisoformat(start_raw)
        except ValueError as exc:
            raise RuntimeError(f"Invalid or missing index dates for {url}.") from exc
        if url in seen:
            continue
        seen.add(url)
        out.append(h)
    out.sort(key=lambda h: ((h.get("startDate") or ""), (h.get("title") or "")))
    if verbose:
        n_virtual = sum(1 for h in out if is_live_online_only(h.get("trainingFormats") or []))
        print(f"Discovered {len(out)} upcoming events/summits from sans.org ({len(hits)} listings checked): "
              f"{len(out) - n_virtual} in-person, {n_virtual} Live Online-only.")
    return out


def split_location(hit: dict) -> tuple[str, str]:
    """'Americas > Washington, DC, United States' -> ('Washington, DC', 'United States')."""
    lvl1 = ((hit.get("eventLocation") or {}).get("lvl1") or "").strip()
    place = lvl1.split(">", 1)[1].strip() if ">" in lvl1 else (hit.get("location") or "").strip()
    if "," in place:
        loc, country = place.rsplit(",", 1)
        loc, country = loc.strip(), country.strip()
    else:
        loc, country = place, place
    if country and country != "United States" and loc.lower() != country.lower():
        loc = f"{loc}, {country}"  # e.g. "Amsterdam, Netherlands"
    elif loc.lower() == country.lower() and country:
        loc = country  # e.g. Singapore
    return loc, country


def parse_event_hero(page_html: str) -> dict:
    """Venue name, address and displayed dates from the event page hero."""
    info = {"venue_title": "", "address": "", "dates_text": "", "has_address_block": False}
    m = re.search(r'class="event-hero__address-title"[^>]*>(.*?)</span>', page_html, re.S)
    if m:
        info["venue_title"] = clean_text(m.group(1))
        info["has_address_block"] = True
    m = re.search(r'class="event-hero__address-description"[^>]*>(.*?)</div>', page_html, re.S)
    if m:
        info["address"] = clean_text(m.group(1))
    m = re.search(r'class="[^"]*event-hero__labels[^"]*"[^>]*>(.*?)</ul>', page_html, re.S)
    if m:
        items = re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S)
        if items:
            info["dates_text"] = clean_text(items[0])
    return info


def live_online_location(hit: dict, fallback: str) -> str:
    """Readable location for a Live Online-only event, e.g. 'Live Online (ET)'."""
    tz = str(hit.get("timezoneAbbreviation") or "").strip()
    city = str(hit.get("city") or "").strip()
    if not tz and city.lower().startswith("virtual -"):
        tz = city.split("-", 1)[1].strip()
    return f"Live Online ({tz})" if tz else "Live Online"


def virtual_region_bucket(row: dict) -> str:
    """Region for Live Online-only events: index region first, then country, title and time zone."""
    lvl0 = (row.get("_lvl0") or "").lower()
    if "americas" in lvl0:
        return "Americas"
    if "asia" in lvl0 or "pacific" in lvl0:
        return "Asia/Pacific"
    if "europe" in lvl0 or "middle east" in lvl0 or "africa" in lvl0:
        return "Europe/Middle East"
    text = " ".join([row.get("country", ""), row.get("event", ""), row.get("_tz", "")]).lower()
    if re.search(r"\b(japan|tokyo|singapore|australia|india|apac|asia|korea|china|hong kong|jst|sgt|ist|aest)\b", text):
        return "Asia/Pacific"
    if re.search(r"\b(united states|us|usa|canada|americas|et|ct|mt|pt|est|edt|cst|pst)\b", text):
        return "Americas"
    return "Europe/Middle East"


def strip_virtual_suffix(venue: str) -> str:
    return re.sub(r"\s*&\s*Virtual\b.*$", "", venue or "", flags=re.I).strip()


_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = tuple(name.title() for name in MONTH_MAP)
_HEADER_DAY = re.compile(
    r"(?:(?:Mon(?:day)?|Tue(?:s(?:day)?)?|Wed(?:nesday)?|Thu(?:rs(?:day)?)?|"
    r"Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?)\.?,?\s+)?"
    r"(?:(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+)?"
    r"(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", re.I,
)


def _header_span(label: str, reference: datetime.date) -> tuple[datetime.date, datetime.date]:
    """Read a full event date or range. Only the second endpoint can omit its month."""
    parts = re.split(r"\s*(?:[-–—]|\bto\b)\s*", label.strip(), flags=re.I)
    a, b = _HEADER_DAY.fullmatch(parts[0]), _HEADER_DAY.fullmatch(parts[-1])
    if len(parts) > 2 or not a or not a[1] or not b:
        raise ValueError("Incomplete date range")
    am = MONTH_MAP[a[1][:3].lower()]
    bm = MONTH_MAP[b[1][:3].lower()] if b[1] else am
    # The year is often shown only at the end, or omitted on summit pages.
    # Resolve those labels against the event's index date, never the host clock.
    rollover = int(bm < am)
    if a[3]:
        ay = int(a[3])
    elif b[3]:
        ay = int(b[3]) - rollover
    else:
        ay = reference.year + int(reference.month - am > 6) - int(am - reference.month > 6)
    by = int(b[3]) if b[3] else ay + rollover
    start = datetime.date(ay, am, int(a[2]))
    end = datetime.date(by, bm, int(b[2]))
    if end < start or (rollover and am - bm <= 6):
        raise ValueError("Reversed date range")
    return start, end


def _header_periods(text: str, reference: datetime.date) -> dict:
    parts = re.split(r"\b(Summit|Training)\b\s*:?\s*", text.strip(), flags=re.I)
    if len(parts) == 1:
        return {"event": _header_span(text, reference)}
    periods = {}
    for key, value in zip(parts[1::2], parts[2::2]):
        name = key.lower()
        if name in periods:
            raise ValueError("Duplicate event period")
        periods[name] = _header_span(value.strip(" ;·|"), reference)
    return periods


def format_date_range(start_iso: str, end_iso: str, compact: bool = False) -> str:
    """Display the same inclusive dates used by the filters, in a stable English format."""
    a = datetime.date.fromisoformat(start_iso)
    b = datetime.date.fromisoformat(end_iso)
    if b < a:
        raise ValueError("Event ends before its start date")

    def day(d):
        weekday = "" if compact else _WEEKDAYS[d.weekday()] + ", "
        return f"{weekday}{_MONTHS[d.month - 1]} {d.day}"

    if a == b:
        return f"{day(a)}, {a.year}"
    if compact and (a.year, a.month) == (b.year, b.month):
        return f"{day(a)}–{b.day}, {b.year}"
    left = day(a) if a.year == b.year else f"{day(a)}, {a.year}"
    return f"{left} – {day(b)}, {b.year}"


def resolve_event_dates(start_iso: str, end_iso: str, dates_text: str, notes: list[str]) -> dict:
    """Reconcile calendar dates once. Course start times belong to individual offerings."""
    first = datetime.date.fromisoformat(start_iso)
    last = datetime.date.fromisoformat(end_iso) if end_iso else None
    if first.isoformat() != start_iso or (last and last.isoformat() != end_iso):
        raise ValueError("Expected calendar dates in YYYY-MM-DD form")
    if last and last < first:
        raise ValueError("Invalid event date order in the index")
    try:
        periods = _header_periods(dates_text, first)
    except ValueError:
        periods = {}
    extra = {}
    if periods:
        start = min(p[0] for p in periods.values())
        end = max(p[1] for p in periods.values())
        # A complete local event range can include an adjacent arrival day.
        # A lone date cannot shorten an indexed range. A split summit may
        # list just one of its two periods in the index.
        close = abs((start - first).days) <= 1 and (not last or abs((end - last).days) <= 1)
        single = start == end and last is not None and last != first
        split = len(periods) == 2 and any(
            first == a and (not last or last == b) for a, b in periods.values()
        )
        use_header = (close and not single) or split
        if start != first or (last and last != end):
            extra["index_start"], extra["index_end"] = start_iso, end_iso
            source = "event page" if use_header else "index"
            index_text = format_date_range(start_iso, end_iso, True) if last else start_iso
            page_text = format_date_range(start.isoformat(), end.isoformat(), True)
            notes.append(f"The SANS index lists {index_text} and the event page shows {page_text}. "
                         f"Filters use the {source} dates. Confirm dates before booking.")
        if use_header:
            first, last = start, end
        else:
            periods = {}
    elif dates_text:
        notes.append("The event page dates could not be parsed. Filters use the SANS index dates.")
    if last is None:
        raise ValueError("No reliable event end date on the page or in the index")
    start_iso, end_iso = first.isoformat(), last.isoformat()
    labels = []
    for name, (a, b) in periods.items():
        if name in ("summit", "training"):
            extra[name + "_start"], extra[name + "_end"] = a.isoformat(), b.isoformat()
            labels.append(f"{name.title()} {format_date_range(a.isoformat(), b.isoformat(), True)}")
    dates = " · ".join(labels) or format_date_range(start_iso, end_iso)
    return {"start": start_iso, "end": end_iso, "dates": dates, **extra}


def note_course_dates(event: dict) -> None:
    """Keep contradictory published course dates visible instead of silently clipping them."""
    codes = sorted({course["code"] for course in event["courses"] for key in ("start", "end")
                    if course.get(key) and not event["start"] <= course[key] <= event["end"]})
    if codes:
        note = (f"Published course dates fall outside the event range for {', '.join(codes)}. "
                "Check the course schedule before booking.")
        if note not in event.get("notes", ""):
            event["notes"] = (event.get("notes", "") + " " + note).strip()


# (keywords, brand_group, parent_brand). First match wins; order matters.
BRAND_RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("hilton", "doubletree", "double tree", "embassy suites", "waldorf", "conrad", "curio", "tapestry",
      "hampton", "homewood", "home2", "canopy", "signia", "lxr", "motto"), "Hilton", "Hilton Honors"),
    (("marriott", "westin", "sheraton", "renaissance", "jw ", "ritz-carlton", "ritz carlton", "gaylord",
      "courtyard", "residence inn", "four points", "st. regis", "st regis", "le meridien", "le méridien",
      "autograph collection", "tribute portfolio", "aloft", "moxy", "delta hotels", "springhill",
      "fairfield", "towneplace", "ac hotel", "luxury collection", "w hotel"), "Marriott", "Marriott Bonvoy"),
    (("hyatt", "andaz", "thompson hotel", "alila"), "Hyatt", "World of Hyatt"),
    (("omni",), "Omni", "Omni Hotels (Select Guest)"),
    (("caesars", "paris las vegas", "horseshoe", "harrah", "flamingo las vegas", "linq", "planet hollywood"),
     "Caesars", "Caesars Rewards (Caesars Entertainment)"),
    (("bellagio", "mgm", "aria resort", "mandalay bay", "luxor", "excalibur", "vdara"), "MGM", "MGM Rewards"),
    (("disney", "swan reserve", "swan and dolphin", "swan & dolphin", "dolphin resort"), "Disney", "Disney resort"),
    (("crowne plaza", "holiday inn", "intercontinental", "hotel indigo", "kimpton", "staybridge", "ihg"),
     "IHG", "IHG One Rewards"),
    (("copthorne", "millennium"), "Millennium", "Millennium Hotels & Resorts"),
    (("radisson",), "Radisson", "Radisson Rewards"),
    (("novotel", "sofitel", "pullman", "mercure", "ibis", "fairmont", "swissotel", "movenpick", "mövenpick", "raffles"),
     "Accor", "Accor Live Limitless"),
    (("nh collection", "nh hotel", "nh "), "NH", "NH Hotels (Minor Hotels)"),
    (("orea",), "OREA", "OREA Hotels & Resorts"),
    (("sana ", "evolution cascais"), "SANA", "SANA Hotels"),
    (("wyndham", "ramada", "days inn", "la quinta"), "Wyndham", "Wyndham Rewards"),
    (("best western",), "Best Western", "Best Western Rewards"),
    (("choice hotels", "comfort inn", "quality inn"), "Choice", "Choice Privileges"),
]
CONF_VENUE_KEYWORDS = ("etc.venues", "etc venues", "conference", "convention", "congress", "expo",
                       "exhibition", "tri-edge", "meeting ctr", "civic", "arena", "campus", "university")


def derive_brand(venue: str, named: bool) -> tuple[str, str]:
    """Return (brand_group, parent_brand) from the venue name."""
    if not named:
        return "TBD", "Venue TBD / Not listed"
    v = " " + (venue or "").lower() + " "
    for keys, group, parent in BRAND_RULES:
        if any(k in v for k in keys):
            return group, parent
    if any(k in v for k in CONF_VENUE_KEYWORDS):
        return "Conf venue", "Conference venue (not a hotel)"
    return "Independent / Other", "Independent hotel / other"


def build_rows_from_sans(verbose: bool = True) -> list[dict]:
    """Discover in-person and Live Online events and read venue/address/dates from each event page hero."""
    hits = discover_event_hits(verbose=verbose)
    pages: dict[int, str] = {}

    def fetch_page(i: int):
        url = SANS_BASE + hits[i]["url"] if hits[i]["url"].startswith("/") else hits[i]["url"]
        try:
            page_html = fetch_url(url, timeout=25)
        except Exception as e:
            raise RuntimeError(f"Could not retrieve event page {url}: {e}") from e
        if not page_html.strip() or _is_bot_challenge(page_html):
            raise RuntimeError(f"Empty or blocked event page: {url}")
        return i, page_html

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for i, html_text in ex.map(fetch_page, range(len(hits))):
            pages[i] = html_text
            if verbose and (len(pages) % 20 == 0 or len(pages) == len(hits)):
                print(f"  Downloaded {len(pages)}/{len(hits)} event pages...", flush=True)

    rows = []
    for i, h in enumerate(hits):
        page_html = pages[i]
        hero = parse_event_hero(page_html)
        location, country = split_location(h)
        raw_title = strip_virtual_suffix(hero["venue_title"])
        address = hero["address"]

        # No street address and the hero just repeats the city/country -> venue not announced yet.
        city_part = location.split(",")[0].strip().lower()
        rt = raw_title.lower()
        city_only = (not address) and (
            not raw_title
            or rt == location.lower()
            or rt == city_part
            or rt == country.lower()
            or rt == f"{city_part}, {country.lower()}"
            or ("," in raw_title and rt.endswith(country.lower()) and not any(
                k in rt for keys, _, _ in BRAND_RULES for k in keys))
        )
        notes = []
        if city_only:
            if raw_title and "," in raw_title:
                hero_city, hero_country = raw_title.rsplit(",", 1)
                hero_city, hero_country = hero_city.strip(), hero_country.strip()
                if hero_city and hero_city.lower() != city_part:
                    notes.append(f"Events listing tags this event's city as {location}; the event page says {raw_title}.")
                    if hero_country:
                        country = hero_country
                    if country and country != "United States" and hero_city.lower() != country.lower():
                        location = f"{hero_city}, {country}"
                    else:
                        location = hero_city
            elif raw_title and raw_title.lower() != location.lower() and raw_title.lower() != country.lower():
                # e.g. hero shows "Dubai" while listing shows "Dubai, United Arab Emirates"
                pass
            venue = f'Not listed (page shows only "{raw_title or location}")'
            venue_status = "Venue not listed on SANS page"
            named = False
        else:
            venue = raw_title or "Venue TBD"
            if venue.lower().startswith("etc venues") or venue.lower().startswith("etc.venues"):
                venue = "etc.venues" + venue[len("etc.venues"):] if venue.lower().startswith("etc.venues") else "etc.venues" + venue[len("etc venues"):]
            venue_status = "Named venue" if raw_title else "Venue not listed on SANS page"
            named = bool(raw_title)
        brand_group, parent_brand = derive_brand(venue, named)

        venue_note_count = len(notes)
        start_iso = (h.get("startDate") or h.get("displayDate") or "")[:10]
        end_iso = (h.get("endDate") or "")[:10]
        try:
            date_fields = resolve_event_dates(start_iso, end_iso, hero["dates_text"], notes)
        except ValueError as exc:
            raise RuntimeError(f"Cannot reconcile event dates for {h['url']}: {exc}") from exc
        if datetime.date.fromisoformat(date_fields["end"]) < first_possible_today():
            continue

        formats = h.get("trainingFormats") or []
        if isinstance(formats, str):
            formats = [formats]
        virtual_event = is_live_online_only(formats)
        fmt = "In-person + Live Online" if any("online" in str(f).lower() or "virtual" in str(f).lower() for f in formats) else "In-person only"
        if virtual_event:
            fmt = "Live Online only"
            location = live_online_location(h, location)
            venue = "Live Online (no physical venue)"
            venue_status = "Live Online event"
            address = ""
            brand_group, parent_brand = "Live Online", "Live Online"
            notes = notes[venue_note_count:]  # Keep schedule discrepancies for online events.

        name = re.sub(r"\s*\|\s*Cybersecurity Training\s*$", "", html_lib.unescape(h.get("title") or "")).strip()
        url = SANS_BASE + h["url"] if h["url"].startswith("/") else h["url"]
        rows.append({
            "scope": "U.S." if country == "United States" else "International",
            "event": name,
            **date_fields,
            "location": location,
            "country": country,
            "event_type": h.get("eventType") or "Training Event",
            "format": fmt,
            "venue": venue,
            "address": address,
            "venue_status": venue_status,
            "parent_brand": parent_brand,
            "brand_group": brand_group,
            "url": url,
            "notes": " ".join(notes),
            "is_virtual_event": virtual_event,
            "_tz": str(h.get("timezoneAbbreviation") or ""),
            "_lvl0": str((h.get("eventLocation") or {}).get("lvl0") or ""),
            "_page_html": page_html,
        })
    return rows


_GEO_CACHE: dict[tuple[str, str], tuple[float, float]] = {}


def _embedded_block(content: str) -> tuple[str, dict, str]:
    """Read exactly one data script. Marker literals in other scripts are irrelevant."""
    tags = list(re.finditer(
        r"""<script\b[^>]*\s+id\s*=\s*(['"])sans-embedded-data\1[^>]*>""",
        content, re.I))
    if len(tags) != 1:
        raise ValueError("Expected one sans-embedded-data script in the selected HTML file.")
    start = tags[0].end()
    close = re.compile(r"</script\s*>", re.I).search(content, start)
    if not close:
        raise ValueError("Unclosed data script in the selected HTML file.")
    body = content[start:close.start()]
    if re.search(r"""\s+type\s*=\s*(['"])application/json\1""", tags[0].group(0), re.I):
        # The JSON script is inert. Keep the markers outside so its text is pure JSON.
        begin = f"<!--{DATA_START_MARKER}-->"
        end = f"<!--{DATA_END_MARKER}-->"
        if (content.count(begin) != 1 or content.count(end) != 1
                or not content[:tags[0].start()].rstrip().endswith(begin)
                or not content[close.end():].lstrip().startswith(end)):
            raise ValueError("Missing, duplicate or misplaced SANS data markers.")
        match = re.fullmatch(r"\s*(\{.*\})\s*", body, re.S)
    else:
        # Older templates put the markers around an inline assignment.
        match = re.fullmatch(
            r"\s*" + re.escape(DATA_START_MARKER) + r"\s*window\.SANS_DATA\s*=\s*"
            r"(\{.*\})\s*;\s*" + re.escape(DATA_END_MARKER) + r"\s*", body, re.S)
        if body.count(DATA_START_MARKER) != 1 or body.count(DATA_END_MARKER) != 1:
            raise ValueError("Invalid or duplicate markers in the embedded SANS data script.")
    if not match:
        raise ValueError("Malformed embedded SANS data.")
    data = json.loads(match.group(1))
    if not isinstance(data.get("events"), list):
        raise ValueError("The existing embedded SANS data has no events array.")
    return content[:start + match.start(1)], data, content[start + match.end(1):]


def _previous_enrichment() -> tuple[dict[str, str], dict[str, bool], dict, dict]:
    """Prefer the embedded data. The optional JSON is a secondary cache only."""
    photos, ctf, delivery, prior_ends = {}, {}, {}, {}
    for path in (HTML_OUT, JSON_OUT):
        try:
            raw = path.read_text(encoding="utf-8")
            previous = _embedded_block(raw)[1] if path == HTML_OUT else json.loads(raw)
            for event in previous["events"]:
                for course in event["courses"]:
                    if type(course.get("has_ctf")) is bool:
                        ctf.setdefault(course["code"], course["has_ctf"])
                    if path == HTML_OUT and course.get("start"):
                        # Never infer delivery across events, sessions or course
                        # variants. Duplicate keys cannot identify a unique class.
                        key = (event["url"], course["code"], course["start"])
                        mode = course.get("delivery")
                        if key in delivery or mode not in ("in_person", "hybrid", "virtual"):
                            mode = None
                        delivery[key] = mode
                        key_end = (event["url"].rstrip("/"), course["code"], course["start"],
                                   course.get("start_time"), course.get("duration"))
                        prior_ends[key_end] = None if key_end in prior_ends else course.get("end")
                    for inst in course.get("instructors", []):
                        if inst.get("name") and inst.get("photo"):
                            photos.setdefault(inst["name"], inst["photo"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Publication validates the HTML independently, before touching either output.
            continue
    return photos, ctf, delivery, prior_ends


def geocode_city(location: str, country: str) -> tuple[float, float]:
    key = (location.strip(), country.strip())
    if key in CITY_COORDS:
        return CITY_COORDS[key]
    if key in _GEO_CACHE:
        return _GEO_CACHE[key]
    city_only = key[0].split(",")[0].strip()
    queries = [f"{key[0]}, {key[1]}"]
    if city_only and city_only != key[0]:
        queries.append(f"{city_only}, {key[1]}")
    for qtext in queries:
        try:
            q = urllib.parse.urlencode({"q": qtext, "format": "json", "limit": 1})
            req = urllib.request.Request(
                f"https://nominatim.openstreetmap.org/search?{q}",
                headers={"User-Agent": "RADAR-updater/1.6.1 (personal event map; stdlib urllib)"},
            )
            with _open_source(req, 10, _GEOCODER_HOSTS) as resp:
                arr = json.loads(resp.read().decode("utf-8"))
                if arr:
                    coords = (float(arr[0]["lat"]), float(arr[0]["lon"]))
                    _GEO_CACHE[key] = coords
                    return coords
        except Exception:
            pass
    raise ValueError(f"Could not locate {location}, {country}. Check the city or retry later. "
                     "The existing map has been kept.")


REGION_AMERICAS = {
    "united states", "usa", "canada", "mexico", "brazil", "argentina", "chile", "colombia", "peru",
    "costa rica", "panama", "puerto rico", "uruguay", "ecuador",
}
REGION_APAC = {
    "singapore", "japan", "australia", "new zealand", "india", "south korea", "korea", "china",
    "hong kong", "taiwan", "malaysia", "indonesia", "thailand", "philippines", "vietnam",
}
# index.html trusts each event's region_bucket and only falls back to its own copy of the table above.
REGION_NAMES = ("Americas", "Asia/Pacific", "Europe/Middle East")


def region_bucket(country: str, scope: str = "", lat: float | None = None, lng: float | None = None) -> str:
    """
    Bucket an event into one of the three RADAR regions: Americas, Asia/Pacific, Europe/Middle East.
    Uses the country first. A blank country falls back to the scope ("U.S." -> Americas),
    then to longitude. Other listed countries in Europe, the Middle East and Africa -> Europe/Middle East.
    """
    c = (country or "").strip().lower()
    if c in REGION_AMERICAS:
        return "Americas"
    if c in REGION_APAC:
        return "Asia/Pacific"
    if c:
        return "Europe/Middle East"
    if (scope or "").strip().lower().startswith("u.s"):
        return "Americas"
    if lat is not None and lng is not None:
        if -170 <= lng <= -30:
            return "Americas"
        if lng >= 60 or lng <= -170:
            return "Asia/Pacific"
    return "Europe/Middle East"


def event_size_tier(course_count: int, event_type: str) -> str:
    if course_count >= 20:
        return "Flagship"
    if course_count >= 10:
        return "Large"
    if course_count >= 4:
        return "Medium"
    if course_count >= 1:
        return "Small"
    if "summit" in (event_type or "").lower():
        return "Summit"
    return "TBD"


def normalize_event_type(raw_type: str, event_name: str, course_count: int) -> str:
    rt = (raw_type or "").strip().lower()
    nm = (event_name or "").strip().lower()
    if "summit" in rt or "summit" in nm:
        return "Summit & Training" if course_count > 0 else "Summit"
    return "Training Event"


def _check_event_page(page: str, courses: list[dict], schedule: list[dict]) -> None:
    """Distinguish a genuine unannounced lineup from missing or truncated markup."""
    if not page.strip() or _is_bot_challenge(page):
        raise ValueError("Empty or blocked event page.")
    if re.search(r"<html\b", page, re.I) and not re.search(r"</html\s*>", page, re.I):
        raise ValueError("Incomplete HTML response.")
    hero = re.search(r'class="[^"]*event-hero__labels[^"]*"[^>]*>(.*?)</ul>', page, re.S)
    advertised = re.search(r"\b(\d+)\s+courses?\b", clean_text(hero[1]), re.I) if hero else None
    # Some events advertise a count before SANS publishes any cards. Once the
    # list is present the advertised count guards against partial parsing.
    if courses and advertised and len(courses) < int(advertised[1]):
        raise ValueError(f"Read only {len(courses)} of {advertised[1]} advertised courses.")
    if not courses:
        # Ignore the site-wide header's featured course card; it is not part of the event lineup.
        lineup_markup = re.sub(r'<article\b[^>]*header-navigation__tabpanel-course-card[^>]*>.*?</article>', '', page, flags=re.S)
        if re.search(r'<article\b[^>]*course-card--is-wide|class="course-card__label-code"', lineup_markup):
            raise ValueError("Course cards were present but none could be read.")
        if (advertised and int(advertised[1]) and
                re.search(r"""<a\b[^>]*\bhref=["']#courses["']""", page, re.I)):
            raise ValueError("The advertised course section returned no readable cards.")
        if not hero and not re.search(r"\bevent-hero__address-title\b", page):
            raise ValueError("Missing event header and course listing.")
    if not schedule and re.search(r'schedule-card__title[^>]*>[^<]*NetWars\b', page, re.I):
        raise ValueError("A published NetWars session was not parsed.")



def _eastern_fallback(now_utc: datetime.datetime) -> datetime.datetime:
    """Convert UTC to US Eastern without zoneinfo (DST: 2nd Sunday Mar to 1st Sunday Nov)."""
    year = now_utc.year
    mar1 = datetime.datetime(year, 3, 1, tzinfo=datetime.timezone.utc)
    dst_start = mar1 + datetime.timedelta(days=(6 - mar1.weekday()) % 7 + 7, hours=7)   # 02:00 EST = 07:00 UTC
    nov1 = datetime.datetime(year, 11, 1, tzinfo=datetime.timezone.utc)
    dst_end = nov1 + datetime.timedelta(days=(6 - nov1.weekday()) % 7, hours=6)          # 02:00 EDT = 06:00 UTC
    if dst_start <= now_utc < dst_end:
        return now_utc.astimezone(datetime.timezone(datetime.timedelta(hours=-4), "EDT"))
    return now_utc.astimezone(datetime.timezone(datetime.timedelta(hours=-5), "EST"))


def local_display_time(now_utc: datetime.datetime) -> datetime.datetime:
    """Machine local time; America/New_York (Eastern) when the local zone can't be determined."""
    try:
        local = now_utc.astimezone()
        if local.tzinfo is not None and local.utcoffset() is not None and (local.tzname() or "").strip():
            return local
    except Exception:
        pass
    try:
        from zoneinfo import ZoneInfo  # Python 3.9+
        return now_utc.astimezone(ZoneInfo("America/New_York"))
    except Exception:
        return _eastern_fallback(now_utc)


def format_display_stamp(local: datetime.datetime) -> str:
    label = (local.tzname() or "").strip()
    if label in ("EDT", "EST"):
        pass
    text = local.strftime("%b") + " " + str(local.day) + local.strftime(", %Y, ") + str(int(local.strftime("%I"))) + local.strftime(":%M %p")
    return (text + (" " + label if label else "")).strip()

def build_dataset(verbose: bool = True) -> dict:
    rows = build_rows_from_sans(verbose=verbose)
    if not rows:
        raise RuntimeError("No upcoming events were discovered on sans.org; leaving existing data unchanged.")
    if verbose:
        print(f"Scraping {len(rows)} sans.org event pages for courses, instructors, and schedules...")

    all_photos: dict[str, str] = {}
    events_raw = [None] * len(rows)

    def process_row(idx: int, row: dict):
        url = row["url"].strip()
        try:
            page_html = row["_page_html"]
            courses, photos, sched, nw_names = parse_event_page(page_html)
            _check_event_page(page_html, courses, sched)
            comm = detect_community_nights(page_html, sched)
        except Exception as e:
            raise RuntimeError(f"Could not read event {url}: {e}") from e
        return idx, row, courses, photos, sched, nw_names, comm

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(process_row, i, r) for i, r in enumerate(rows)]
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            idx, row, courses, photos, sched, nw_names, comm = fut.result()
            done += 1
            all_photos.update(photos)
            events_raw[idx] = (row, courses, sched, nw_names, comm)
            if verbose and (done % 20 == 0 or done == len(rows)):
                print(f"  Scraped {done}/{len(rows)} event pages...")

    # 1. Scrape official course pages once per unique course code for verified CTF presence
    unique_course_urls: dict[str, str] = {}
    for _, courses, _, _, _ in events_raw:
        for c in courses:
            if not unique_course_urls.get(c["code"]):
                unique_course_urls[c["code"]] = c.get("course_url") or ""

    if verbose:
        print(f"Checking {len(unique_course_urls)} unique official course pages for verified CTFs...")

    course_ctf_map: dict[str, bool] = {}
    previous_photos, previous_ctf, previous_delivery, prior_ends = _previous_enrichment()
    course_sessions = {code: {} for code in unique_course_urls}
    reused_ctf = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(scrape_course_ctf, code, url, course_sessions[code]): code for code, url in unique_course_urls.items()}
        for fut in concurrent.futures.as_completed(futs):
            code = futs[fut]
            flag = fut.result()
            if flag is None:
                if code not in previous_ctf:
                    raise RuntimeError(f"Could not check the course page for {code} and no previous CTF flag is available.")
                flag = previous_ctf[code]
                reused_ctf.append(code)
            course_ctf_map[code] = flag
            if verbose and (len(course_ctf_map) % 20 == 0 or len(course_ctf_map) == len(futs)):
                print(f"  Checked {len(course_ctf_map)}/{len(futs)} course pages...", flush=True)
    if verbose and reused_ctf:
        print("Kept previous CTF flags for unavailable pages: " + ", ".join(sorted(reused_ctf)))

    # 2. Fetch missing instructor profile headshots
    missing_profiles: dict[str, str] = {}
    for _, courses, _, _, _ in events_raw:
        for c in courses:
            for inst in c["instructors"]:
                nm = inst["name"]
                if not is_tbd_instructor(nm) and nm not in all_photos and inst.get("profile_url"):
                    missing_profiles[nm] = inst["profile_url"]

    if verbose:
        print(f"Found {len(all_photos)} instructor photos on event pages; fetching {len(missing_profiles)} remaining profiles...")

    if missing_profiles:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(scrape_profile_photo, nm, url): nm for nm, url in missing_profiles.items()}
            for done, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                nm = futs[fut]
                photo = fut.result()
                if photo:
                    all_photos[nm] = photo
                if verbose and (done % 20 == 0 or done == len(futs)):
                    print(f"  Checked {done}/{len(futs)} instructor profiles...", flush=True)

    # 2b. If sans.org blocked some profile requests, keep headshots saved from the previous update
    carried = 0
    all_instructor_names = {
        inst["name"] for _, courses, _, _, _ in events_raw for c in courses for inst in c["instructors"]
        if not is_tbd_instructor(inst["name"])
    }
    for nm in all_instructor_names:
        if nm not in all_photos and nm in previous_photos:
            all_photos[nm] = previous_photos[nm]
            carried += 1
    if verbose and carried:
        print(f"Kept {carried} instructor headshots from the previous update (profile pages unavailable this run).")

    # 3. Assemble event objects
    city_buckets: dict[tuple[str, str], list[int]] = {}
    events = []
    retained_modes = 0
    for idx, (row, courses, sched, nw_names, comm) in enumerate(events_raw):
        code_counts = Counter(c["code"] for c in courses)
        for c in courses:
            if c.get("start") or code_counts[c["code"]] == 1:
                _apply_course_session(c, row, course_sessions[c["code"]], prior_ends)
        sessions = Counter((c["code"], c.get("start")) for c in courses)
        for c in courses:
            c["has_ctf"] = course_ctf_map[c["code"]]
            # Registration controls may disappear when enrollment closes.
            session = (c["code"], c.get("start"))
            if c.get("delivery") in (None, "", "unknown") and sessions[session] == 1:
                mode = previous_delivery.get((row["url"], *session))
                if mode:
                    c["delivery"] = mode
                    c["delivery_from_previous"] = True
                    retained_modes += 1
            for inst in c["instructors"]:
                if not inst.get("photo") and inst["name"] in all_photos:
                    inst["photo"] = all_photos[inst["name"]]

        start_iso = row["start"].strip()
        end_iso = row["end"].strip()
        virtual_event = bool(row.get("is_virtual_event"))
        if virtual_event:
            lat, lng = None, None  # Live Online events have no physical location; never invent coordinates.
        else:
            lat, lng = geocode_city(row["location"], row["country"])
            city_key = (row["location"].strip(), row["country"].strip())
            city_buckets.setdefault(city_key, []).append(idx)
        if virtual_event:
            for c in courses:
                c["delivery"] = "virtual"
                c.pop("delivery_from_previous", None)

        ev_type = normalize_event_type(row["event_type"], row["event"], len(courses))
        special_count = sum(len(d["items"]) for d in sched)
        has_netwars = len(nw_names) > 0
        has_special = special_count > 0

        ev = {
            "id": f"ev-{idx+1:03d}",
            "name": row["event"].strip(),
            "scope": row["scope"].strip(),
            "dates": row["dates"].strip(),
            "start": start_iso,
            "end": end_iso,
            **{key: row[key] for key in ("summit_start", "summit_end", "training_start",
                                          "training_end", "index_start", "index_end") if key in row},
            "location": row["location"].strip(),
            "country": row["country"].strip(),
            "region_bucket": virtual_region_bucket(row) if virtual_event else region_bucket(row["country"], row.get("scope", "")),
            "is_virtual_event": virtual_event,
            "event_type": ev_type,
            "format": row["format"].strip(),
            "venue": row["venue"].strip() or "Venue TBD",
            "address": row["address"].strip(),
            "venue_status": row["venue_status"].strip(),
            "parent_brand": row["parent_brand"].strip() or "TBD",
            "brand_group": row["brand_group"].strip() or "TBD",
            "url": row["url"].strip(),
            "notes": row.get("notes", "").strip(),
            "lat": lat,
            "lng": lng,
            "course_count": len(courses),
            "ctf_course_count": sum(1 for c in courses if c["has_ctf"]),
            "size_tier": event_size_tier(len(courses), ev_type),
            "has_netwars": has_netwars,
            "netwars_events": nw_names,
            "has_community_night": len(comm) > 0,
            "community_nights": comm,
            "has_special_events": has_special,
            "special_event_count": special_count,
            "special_schedule": sched,
            "colocated_events": [],
            "courses": courses,
            "scrape_error": "",
        }
        note_course_dates(ev)
        events.append(ev)

    if verbose and retained_modes:
        print(f"Kept previous delivery modes for {retained_modes} matching course sessions.")

    # 4. Detect co-located / overlapping events in the same city & week (or same hotel)
    for i in range(len(events)):
        for j in range(i + 1, len(events)):
            a, b = events[i], events[j]
            if a["location"] == b["location"] and a["country"] == b["country"] and not a.get("is_virtual_event") and not b.get("is_virtual_event"):
                # Check date overlap (within 1 day buffer)
                a_s, a_e = datetime.date.fromisoformat(a["start"]), datetime.date.fromisoformat(a["end"])
                b_s, b_e = datetime.date.fromisoformat(b["start"]), datetime.date.fromisoformat(b["end"])
                if a_s <= b_e and b_s <= a_e:
                    same_venue = (a["venue"].lower() == b["venue"].lower() and a["venue_status"] == "Named venue")
                    a["colocated_events"].append({
                        "id": b["id"], "name": b["name"], "dates": b["dates"],
                        "event_type": b["event_type"], "venue": b["venue"], "same_venue": same_venue,
                    })
                    b["colocated_events"].append({
                        "id": a["id"], "name": a["name"], "dates": a["dates"],
                        "event_type": a["event_type"], "venue": a["venue"], "same_venue": same_venue,
                    })

    # 5. Subtle spiral/ring offset for co-located pins
    for city_key, idxs in city_buckets.items():
        if len(idxs) > 1:
            n = len(idxs)
            for k, ev_idx in enumerate(idxs):
                if k == 0:
                    continue
                angle = (2 * math.pi * (k - 1)) / max(1, n - 1)
                radius = 0.018 * (1 + (k - 1) // 8 * 0.7)
                events[ev_idx]["lat"] = round(events[ev_idx]["lat"] + radius * math.cos(angle), 5)
                events[ev_idx]["lng"] = round(events[ev_idx]["lng"] + radius * math.sin(angle), 5)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    dataset = {
        "updated_at": format_display_stamp(local_display_time(now_utc)),
        "updated_iso": now_utc.isoformat(timespec="seconds"),
        "source": "https://www.sans.org/cyber-security-training-events",
        "stats": _summary(events),
        "events": events,
    }
    return dataset


def _summary(events: list[dict]) -> dict:
    courses = [c for ev in events for c in ev["courses"]]
    codes = {c["code"] for c in courses}
    ctf_codes = {c["code"] for c in courses if c["has_ctf"]}
    named = [i for c in courses for i in c["instructors"] if not is_tbd_instructor(i["name"])]
    instructors = {i["name"] for i in named}
    with_photos = {i["name"] for i in named if i.get("photo")}
    return {
        "total_events": len(events),
        "regions": {b: sum(1 for ev in events if ev["region_bucket"] == b) for b in REGION_NAMES},
        "total_offerings": sum(ev["course_count"] for ev in events),
        "unique_courses": len(codes),
        "ctf_courses": len(ctf_codes),
        "unique_instructors": len(instructors),
        "instructors_with_photos": len(with_photos),
        "events_with_netwars": sum(1 for ev in events if ev["has_netwars"]),
        "events_with_community_night": sum(1 for ev in events if ev["has_community_night"]),
        "events_with_special": sum(1 for ev in events if ev["has_special_events"]),
        "live_online_events": sum(1 for ev in events if ev.get("is_virtual_event")),
        "colocated_pairs": sum(len(ev["colocated_events"]) for ev in events) // 2,
    }


def _required_text(record: dict, field: str) -> str:
    value = record.get(field) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {field} in the schedule.")
    return value


def _records(record: dict, field: str) -> list[dict]:
    items = record.get(field)
    if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
        raise ValueError(f"Invalid {field} list in the schedule.")
    return items


def _date_range(record: dict, label: str, prefix: str = "", required: bool = False) -> None:
    start = record.get(prefix + "start", "")
    end = record.get(prefix + "end", "")
    if not required and start == end == "":
        return
    # Some course dates are outside the event window. Retain those with their
    # original notes, and allow an unknown course end without inventing a date.
    try:
        first = datetime.date.fromisoformat(start)
        last = datetime.date.fromisoformat(end) if end != "" else None
        if (first.isoformat() == start and
                ((last is None and not required) or
                 (last is not None and last.isoformat() == end and last >= first))):
            return
    except (ValueError, TypeError):
        pass
    raise ValueError(f"Invalid or reversed {prefix.rstrip('_') or 'calendar'} dates for {label}.")


def validate_publication(data: dict) -> None:
    """Check a standalone candidate before publication, without changing any fields."""
    stamp = _required_text(data, "updated_iso")
    if datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("The snapshot time must include its UTC offset.")
    _source_url(_required_text(data, "source"), _SANS_HOSTS, "schedule source")
    events = _records(data, "events")
    if not events:
        raise ValueError("Cannot publish an empty event list.")
    ids, urls = set(), set()
    for ev in events:
        key = _required_text(ev, "id")
        url = _required_text(ev, "url")
        _source_url(url, _SANS_HOSTS, key)
        path = urllib.parse.urlsplit(url).path.rstrip("/")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key) or key in ids or not path or path in urls:
            raise ValueError(f"Invalid or duplicate event ID or URL for {key}.")
        ids.add(key)
        urls.add(path)
        _required_text(ev, "name")
        _required_text(ev, "location")
        if ev.get("scrape_error") or ev.get("region_bucket") not in REGION_NAMES:
            raise ValueError(f"Incomplete event or invalid region for {key}.")
        _date_range(ev, key, required=True)
        for prefix in ("index_", "summit_", "training_"):
            _date_range(ev, key, prefix)
        courses = _records(ev, "courses")
        if type(ev.get("course_count")) is not int or ev["course_count"] != len(courses):
            raise ValueError(f"Inconsistent course count for {key}.")
        if type(ev.get("is_virtual_event")) is not bool:
            raise ValueError(f"Unknown event format for {key}.")
        if ev["is_virtual_event"]:
            if (ev.get("lat") is not None or ev.get("lng") is not None
                    or any(c.get("delivery") != "virtual" for c in courses)):
                raise ValueError(f"Unexpected location or delivery mode at Live Online event {key}.")
        else:
            for field, limit in (("lat", 90), ("lng", 180)):
                value = ev.get(field)
                if type(value) not in (float, int) or not -limit <= value <= limit:
                    raise ValueError(f"Invalid {field} for {key}.")
        for c in courses:
            code = _required_text(c, "code")
            _required_text(c, "title")
            if (not re.fullmatch(r"[A-Z]{2,8}[0-9]{3,4}[A-Z]?", code)
                    or c.get("delivery") not in ("in_person", "virtual", "hybrid", "unknown")
                    or type(c.get("has_ctf")) is not bool):
                raise ValueError(f"Invalid course metadata for {code} at {key}.")
            _date_range(c, code)
            if c.get("course_url", "") != "":
                _source_url(c["course_url"], _SANS_HOSTS, code)
            instructors = _records(c, "instructors")
            if not instructors:
                raise ValueError(f"Missing instructor or TBD status for {code} at {key}.")
            for person in instructors:
                _required_text(person, "name")
                if person.get("profile_url", "") != "":
                    _source_url(person["profile_url"], _SANS_HOSTS, "instructor profile")
                if person.get("photo", "") != "":
                    _source_url(person["photo"], _IMAGE_HOSTS, "instructor photo")
        sessions = [item for day in _records(ev, "special_schedule") for item in _records(day, "items")]
        for item in sessions:
            _required_text(item, "title")
        wars = ev.get("netwars_events")
        if not isinstance(wars, list) or not all(isinstance(name, str) for name in wars):
            raise ValueError(f"Invalid NetWars schedule for {key}.")
        if (ev.get("special_event_count") != len(sessions)
                or ev.get("ctf_course_count") != sum(c["has_ctf"] for c in courses)
                or ev.get("has_special_events") is not bool(sessions)
                or ev.get("has_netwars") is not bool(wars)
                or ev.get("has_community_night") is not bool(_records(ev, "community_nights"))):
            raise ValueError(f"Inconsistent event summary for {key}.")
    for ev in events:
        for pair in _records(ev, "colocated_events"):
            other = _required_text(pair, "id")
            if other not in ids or other == ev["id"]:
                raise ValueError("Invalid co-located event reference.")
    actual = data.get("stats")
    expected = _summary(events)
    if not expected["total_offerings"]:
        raise ValueError("No offerings were recovered across the entire event index.")
    for name, count in expected.items():
        if not isinstance(actual, dict) or type(actual.get(name)) is not type(count) or actual[name] != count:
            raise ValueError(f"Invalid or inconsistent schedule total: {name}.")


def _check_coverage(dataset: dict, previous: dict) -> None:
    """Reject incomplete candidates. Expired events do not count as lost coverage."""
    validate_publication(dataset)
    current = {ev["url"].rstrip("/"): ev for ev in dataset["events"]}
    today = first_possible_today().isoformat()
    active = {e["url"].rstrip("/"): e for e in previous["events"] if e.get("end", "") >= today}
    # Permit ordinary cancellations, but block a disappearing index page or
    # a widespread change in format tags even when the index reports success.
    if len(current.keys() & active.keys()) < len(active) * 0.75:
        raise ValueError("More than 25% of previously listed, unexpired events are missing. Retry after verifying the index.")
    for url in active.keys() & current.keys():
        old, new = active[url], current[url]
        if len(new["courses"]) < len(old["courses"]) * 0.75:
            raise ValueError(f"More than 25% of a published course lineup disappeared: {url}")
        if old.get("special_schedule") and not new.get("special_schedule"):
            raise ValueError(f"A published event schedule disappeared: {url}")
        for label, known in (
            ("instructors", lambda c: any(not is_tbd_instructor(i["name"]) for i in c["instructors"])),
            ("delivery modes", lambda c: c.get("delivery") in ("hybrid", "in_person", "virtual")),
            ("course dates", lambda c: bool(c.get("start"))),
        ):
            # Only compare courses still offered at this event.
            prior = {c["code"] for c in old["courses"] if known(c)}
            prior.intersection_update(c["code"] for c in new["courses"])
            now = {c["code"] for c in new["courses"] if known(c)}
            if prior and len(now & prior) < 0.5 * len(prior):
                raise ValueError(f"Lost most previously published {label}: {url}")


def _snapshot_marker(data: dict) -> str:
    """Summarize displayed event content independently of the daily fetch time."""
    stamp = datetime.datetime.fromisoformat(data["updated_iso"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("The snapshot needs a UTC offset.")
    utc = stamp.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")
    # Scrape provenance flags may change even when the actual details do not.
    events = []
    for event in data["events"]:
        courses = [{k: v for k, v in course.items() if k not in
                    ("delivery_from_previous", "end_from_previous")}
                   for course in event["courses"]]
        events.append(dict(event, courses=courses))
    payload = json.dumps(events, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f'<meta name="radar-snapshot" content="{utc}|{digest}" />'


def _render_html(content: str, dataset: dict) -> bytes:
    prefix, previous, suffix = _embedded_block(content)
    _check_coverage(dataset, previous)
    # Saved browser copies may omit the slash on a void tag. Leave pre-1.4 HTML alone.
    head, boundary, rest = prefix.partition("</head>")
    if boundary and 'name="radar-snapshot"' in head:
        head, count = re.subn(r'<meta name="radar-snapshot" content="[^"]*"\s*/?>',
                              _snapshot_marker(dataset), head)
        if count != 1:
            raise ValueError("Expected exactly one RADAR snapshot marker.")
        prefix = head + boundary + rest
    # Escape at the HTML parser boundary, including mixed-case end tags,
    # comment openers and literal data markers in scraped text.
    raw = json.dumps(dataset, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    raw = (raw.replace("<", r"\u003c").replace("/*__", r"\u002f*__")
           .replace("\u2028", r"\u2028").replace("\u2029", r"\u2029"))
    rendered = prefix + raw + suffix
    if _embedded_block(rendered) != (prefix, dataset, suffix):
        raise ValueError("Embedded data did not survive HTML serialization.")
    return rendered.encode("utf-8")


def _read_optional(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _publish(outputs: dict[Path, tuple[bytes | None, bytes]]) -> None:
    """Prepare and verify every file, then atomically replace each, HTML last."""
    with ExitStack() as cleanup:
        def stage(target: Path, content: bytes) -> Path:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".radar-", delete=False) as f:
                path = Path(f.name)
                cleanup.callback(path.unlink, missing_ok=True)
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            if path.read_bytes() != content:
                raise OSError(f"Failed to verify staged {target.name}.")
            if target.exists():
                os.chmod(path, target.stat().st_mode & 0o777)
            return path

        staged = {p: stage(p, new) for p, (_, new) in outputs.items()}
        backups = {p: stage(p, old) for p, (old, _) in outputs.items() if old is not None}
        for path, (old, _) in outputs.items():
            if _read_optional(path) != old:
                raise RuntimeError(f"{path.name} changed during the update. Retry with the current files.")
        for path, tmp in backups.items():
            os.replace(tmp, path.with_name(path.name + ".bak"))
        committed = []
        try:
            for path, tmp in staged.items():
                os.replace(tmp, path)
                committed.append(path)
        except BaseException:
            # A locked HTML file on Windows, for example, can prevent the
            # last rename. Restore the sidecar or remove it on the first run.
            for path in reversed(committed):
                if path in backups:
                    os.replace(path.with_name(path.name + ".bak"), path)
                else:
                    path.unlink(missing_ok=True)
            raise


def inject_into_html(dataset: dict, html_path: Path | None = None) -> bool:
    """Update a standalone HTML file or raise without truncating it."""
    if html_path is None:
        html_path = HTML_OUT
    before = html_path.read_bytes()
    _publish({html_path: (before, _render_html(before.decode("utf-8"), dataset))})
    return True


def run_update(verbose: bool = True) -> dict:
    before_html = HTML_OUT.read_bytes()
    template = before_html.decode("utf-8")
    _embedded_block(template)  # Fail before network requests if the template is damaged.
    before_json = _read_optional(JSON_OUT)
    dataset = build_dataset(verbose=verbose)
    updated_html = _render_html(template, dataset)
    updated_json = json.dumps(dataset, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if json.loads(updated_json) != dataset:
        raise ValueError("JSON output did not survive serialization.")
    _publish({JSON_OUT: (before_json, updated_json), HTML_OUT: (before_html, updated_html)})
    if verbose:
        st = dataset["stats"]
        print("\n=== UPDATE COMPLETE ===")
        print(f"Events: {st['total_events']} ({st['total_events'] - st.get('live_online_events', 0)} in-person, {st.get('live_online_events', 0)} Live Online-only) | Course offerings: {st['total_offerings']} | Unique courses: {st['unique_courses']} ({st['ctf_courses']} verified CTF)")
        print(f"Community Night events: {st['events_with_community_night']}")
        print(f"NetWars events: {st['events_with_netwars']} | Special-event schedules: {st['events_with_special']} | Co-located pairs: {st['colocated_pairs']}")
        print(f"Instructors: {st['unique_instructors']} ({st['instructors_with_photos']} with photos)")
        print(f"Updated HTML: {HTML_OUT} (previous version: {HTML_OUT.name}.bak)")
    return dataset


HELPER_SERVICE = "sans-map-updater"
_LOOPBACK_ORIGIN_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?", re.I)
_TOKEN_QUERY_RE = re.compile(r"(token=)[^&\s\"']*", re.I)


def _helper_origin_allowed(origin: str | None) -> bool:
    """Browsers send Origin: null from a file:// page. Any other website's origin is refused before work starts."""
    if origin is None:
        return True  # Not a cross-origin browser request (a terminal tool, for example). The token still applies.
    origin = origin.strip()
    return origin == "null" or bool(_LOOPBACK_ORIGIN_RE.fullmatch(origin))


def new_helper_token() -> str:
    """Short enough to copy by hand, too long to guess while the helper runs."""
    return "-".join(secrets.token_hex(2) for _ in range(3))


def make_helper_server(port: int, token: str) -> http.server.ThreadingHTTPServer:
    """Build the local helper. Requests need a loopback Host header, an allowed Origin and the session token.

    Only one update runs at a time. Health checks still answer while an update runs.
    """
    token = token.strip().lower()
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if port == 80:
        allowed_hosts |= {"127.0.0.1", "localhost"}
    update_lock = threading.Lock()

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "RadarHelper/2"
        sys_version = ""

        def _cors(self):
            origin = self.headers.get("Origin")
            if origin is not None and _helper_origin_allowed(origin):
                self.send_header("Access-Control-Allow-Origin", origin.strip())
                self.send_header("Vary", "Origin")
            self.send_header("Cache-Control", "no-store")

        def _request_allowed(self) -> bool:
            # DNS rebinding arrives with the attacker's host name; a hostile web page sends its own Origin.
            host = (self.headers.get("Host") or "").strip().lower()
            if host not in allowed_hosts:
                self.reply(403, {"error": f"Use http://127.0.0.1:{port} to reach this helper."})
                return False
            if not _helper_origin_allowed(self.headers.get("Origin")):
                self.reply(403, {"error": "This helper only answers a local RADAR HTML file opened on this computer."})
                return False
            return True

        def reply(self, status, result):
            payload = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (ConnectionResetError, BrokenPipeError):
                print("Browser disconnected. Check the update result above.")

        def do_OPTIONS(self):
            if not self._request_allowed():
                return
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            if (self.headers.get("Access-Control-Request-Private-Network") or "").lower() == "true":
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if not self._request_allowed():
                return
            parts = urllib.parse.urlsplit(self.path)
            if parts.path not in ("/health", "/update"):
                self.reply(404, {"error": "Unknown helper path"})
                return
            supplied = (urllib.parse.parse_qs(parts.query).get("token") or [""])[0].strip().lower()
            if not supplied:
                self.reply(401, {"error": "Missing helper token. Paste the token shown in the helper terminal into the "
                                          "Update dialog. If the dialog has no token box, use the RADAR HTML file "
                                          "that came with this updater."})
                return
            if not hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")):
                self.reply(403, {"error": "Wrong helper token. Copy the token shown in the helper terminal. "
                                          "It changes every time the helper starts."})
                return
            if parts.path == "/health":
                self.reply(200, {"ok": True, "service": HELPER_SERVICE, "busy": update_lock.locked()})
                return
            if not update_lock.acquire(blocking=False):
                self.reply(409, {"error": "An update is already running. Wait for it to finish in the terminal, then retry."})
                return
            try:
                dataset = run_update(verbose=True)
            except Exception as exc:
                message = str(exc) or type(exc).__name__
                print(f"Update failed: {message}")
                self.reply(500, {"error": message})
            else:
                self.reply(200, dataset)
            finally:
                update_lock.release()

        def log_message(self, fmt, *args):
            print("[helper] " + _TOKEN_QUERY_RE.sub(r"\1***", fmt % args))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.update_lock = update_lock
    return server


def serve_helper(port: int = 8765):
    token = new_helper_token()
    with make_helper_server(port, token) as server:
        print(f"RADAR helper listening on http://127.0.0.1:{port}")
        print(f"Helper token: {token}")
        print("  Paste this token into the Update dialog (option 2). A new token is printed each time the helper starts.")
        print(f"Updates {HTML_OUT}. Press Ctrl+C when finished.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            if server.update_lock.locked():
                print("Finishing the running update so both files stay consistent. Press Ctrl+C again to stop now.")
                try:
                    while server.update_lock.locked():
                        time.sleep(0.2)
                except KeyboardInterrupt:
                    pass
            raise


def select_html(filename: str | None) -> Path:
    """Select one file beside the script, never by date or directory order."""
    if filename is not None:
        if not filename or Path(filename).name != filename or Path(filename).suffix.lower() != ".html":
            raise ValueError('Use --html "filename.html" for a file in the updater folder.')
        target = BASE_DIR / filename
    else:
        target = BASE_DIR / "index.html"
        candidates = sorted(p for p in BASE_DIR.iterdir()
                            if (p.name.lower().startswith(("radar_v", "sans_radar", "radar (", "index (")) or
                                p.name.lower() in ("index.html", "radar.html")) and
                            p.suffix.lower() == ".html" and p.is_file())
        if target.is_file():
            if len(candidates) > 1:
                print('Only index.html will be updated. To select another copy, '
                      'use --html "filename.html".', file=sys.stderr)
        elif len(candidates) == 1:
            target = candidates[0]
        elif candidates:
            raise ValueError('Multiple RADAR copies found. Choose one with --html "filename.html". '
                             'Files found: ' + ', '.join(p.name for p in candidates))
    if not target.is_file():
        raise FileNotFoundError(f"Could not find {target.name} in {BASE_DIR}. "
                                'Extract both files together or specify --html "filename.html".')
    if target.is_symlink():
        raise ValueError("Place the actual HTML file beside the updater instead of a symbolic link.")
    return target


def main():
    global HTML_OUT
    parser = argparse.ArgumentParser(description="Update RADAR from sans.org (Python 3.8+)")
    parser.add_argument("--version", action="version", version="RADAR v1.6.1")
    parser.add_argument("--html", metavar="FILENAME", help="Choose an HTML file beside this script")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true",
                      help="Start the local helper for the in-page Update dialog (prints a one-time token)")
    mode.add_argument("--check", action="store_true",
                      help="Check file selection and embedded data without writing or contacting SANS")
    mode.add_argument("--open", action="store_true", help="Open the updated file after a successful refresh")
    parser.add_argument("--port", type=int, default=8765, help="Helper port (1–65535, default 8765)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be an integer between 1 and 65535")
    try:
        HTML_OUT = select_html(args.html)
        print(f"Selected HTML: {HTML_OUT}", flush=True)
        if args.check or args.serve:
            data = _embedded_block(HTML_OUT.read_text(encoding="utf-8"))[1]
            if args.check:
                validate_publication(data)
                print(f"Local check passed. {len(data['events'])} events, "
                      f"{data['stats']['total_offerings']} offerings. No live data fetched or files changed.")
                return
        if args.serve:
            serve_helper(args.port)
        else:
            run_update(verbose=True)
            if args.open:
                try:
                    import webbrowser
                    if not webbrowser.open(HTML_OUT.as_uri()):
                        print(f"Open the updated file manually: {HTML_OUT}")
                except Exception as exc:
                    print(f"Update saved. Open {HTML_OUT} manually. Browser launch failed ({exc}).")
    except KeyboardInterrupt:
        parser.exit(130, "Stopped.\n")
    except Exception as exc:
        parser.exit(1, f"RADAR failed: {str(exc) or type(exc).__name__}\n")


if __name__ == "__main__":
    main()
