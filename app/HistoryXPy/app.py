import calendar
import re
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from threading import Timer

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

WIKI_API  = "https://en.wikipedia.org/w/api.php"
WIKI_REST = "https://en.wikipedia.org/api/rest_v1"
HEADERS   = {"User-Agent": "HistoryX/1.0 (educational history lookup app)"}

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/events")
def api_events():
    month = request.args.get("month", "").strip()
    year  = request.args.get("year",  "").strip()

    if not month or not year:
        return jsonify({"error": "month and year are required"}), 400

    try:
        events = fetch_events(month, year)
        return jsonify({"events": events})
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Unexpected error: {e}"}), 500


@app.route("/api/summary")
def api_summary():
    title = request.args.get("title", "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400

    try:
        url = f"{WIKI_REST}/page/summary/{requests.utils.quote(title, safe='')}"
        res = requests.get(url, headers=HEADERS, timeout=10)
        if res.status_code == 404:
            return jsonify({"error": "Article not found"}), 404
        res.raise_for_status()
        return jsonify(res.json())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Main fetch logic ─────────────────────────────────────────────────────────

def fetch_events(month_name: str, year: str) -> list[dict]:
    """
    Two-strategy fetch:
      1. Wikipedia month/year article (or year article fallback) — great for historical dates.
      2. Wikipedia 'On This Day' API for each day 1–N, filtered to the requested year
         — works for any date including recent years where no dedicated article exists.
    """
    # Strategy 1: Wikipedia article approach
    html, year_target = _fetch_article(f"{month_name}_{year}")
    if html:
        if year_target:
            year_html, _ = _fetch_article(year_target)
            events = _extract_from_year_article(year_html, month_name) if year_html else []
        else:
            events = parse_events(html, month_name)

        if events:
            return events

    # Strategy 2: On-This-Day API — fetch every day in parallel, keep only the requested year
    events = _fetch_onthisday_month(month_name, year)
    if events:
        return events

    raise LookupError(
        f"No events found for {month_name} {year}. "
        "Wikipedia may not have coverage for this date yet."
    )


# ── Strategy 1: Wikipedia article parsers ────────────────────────────────────

@lru_cache(maxsize=32)
def _fetch_article(page_title: str) -> tuple:
    """
    Fetch a Wikipedia article (cached). Returns (html, year_slug) where
    year_slug is the base article to fall back to when this page is a
    section redirect (e.g. 'November_2020' → '2020').
    """
    params = {
        "action": "parse",
        "page":   page_title,
        "prop":   "text",
        "format": "json",
    }
    try:
        res  = requests.get(WIKI_API, params=params, headers=HEADERS, timeout=15)
        data = res.json()
    except Exception:
        return None, None

    if "error" in data:
        return None, None

    html = data["parse"]["text"]["*"]
    soup = BeautifulSoup(html, "html.parser")

    # Redirect pages have <div class="redirectMsg"> with the target link
    redirect_div = soup.find("div", class_="redirectMsg")
    if redirect_div:
        link = redirect_div.find("a", href=True)
        if link:
            href = str(link.get("href", ""))
            if "/wiki/" in href:
                slug      = href.split("/wiki/", 1)[1]   # e.g. "2020#November"
                year_slug = slug.split("#")[0]            # e.g. "2020"
                if year_slug:
                    return html, year_slug

    return html, None


def parse_events(html: str, month_name: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    for span in soup.find_all("span", class_="mw-editsection"):
        span.decompose()

    if soup.find("div", class_="redirectMsg"):
        return []

    # Detect day-per-heading format: "May 1 , 1912 (Wednesday)"
    h2_texts = [h.get_text(" ", strip=True) for h in soup.find_all("h2")]
    date_h2s = sum(1 for t in h2_texts if re.search(r"\w+ \d+\s*,\s*\d{4}", t))

    if date_h2s > 3:
        return _extract_day_headings(soup)

    events = _extract_from_events_section(soup, month_name)
    if not events:
        events = _extract_dated_fallback(soup, month_name)
    return events


def _extract_day_headings(soup: BeautifulSoup) -> list[dict]:
    """Day-per-h2 articles: <h2>May 1, 1912 (Wednesday)</h2> → list items."""
    events       = []
    current_date = ""
    STOP = re.compile(r"reference|note|see also|external|birth|death", re.I)

    for el in soup.find_all(["h2", "ul", "ol"]):
        if el.name == "h2":
            text = el.get_text(" ", strip=True)
            m = re.match(r"(\w+ \d+)\s*,\s*\d{4}", text)
            if m:
                current_date = m.group(1)
            elif STOP.search(text):
                current_date = ""
        elif el.name in ("ul", "ol") and current_date:
            if el.find_parent("li"):
                continue
            for li in el.find_all("li", recursive=False):
                ev = _parse_li(li, current_date, "")
                if ev:
                    events.append(ev)

    return events


def _extract_from_events_section(soup: BeautifulSoup, month_name: str) -> list[dict]:
    """Standard 'Events' h2 section with optional day h3 sub-headings."""
    events    = []
    in_events = False
    day_label = ""

    for el in soup.find_all(["h2", "h3", "h4", "ul", "ol"]):
        if el.name == "h2":
            heading   = el.get_text(" ", strip=True).lower()
            in_events = "event" in heading
            if re.search(r"birth|death|reference|note|see also|external", heading):
                in_events = False
            day_label = ""
        elif el.name in ("h3", "h4") and in_events:
            day_label = el.get_text(" ", strip=True)
        elif el.name in ("ul", "ol") and in_events:
            if el.find_parent("li"):
                continue
            for li in el.find_all("li", recursive=False):
                ev = _parse_li(li, day_label, month_name)
                if ev:
                    events.append(ev)

    return events


def _extract_dated_fallback(soup: BeautifulSoup, month_name: str) -> list[dict]:
    """Grab any <li> that starts with a recognisable date pattern."""
    pattern = re.compile(r"^\d{1,2}\s*[–—\-]|^" + re.escape(month_name) + r"\s+\d", re.I)
    events  = []
    for li in soup.find_all("li"):
        text = li.get_text(" ", strip=True)
        if pattern.match(text):
            ev = _parse_li(li, "", month_name)
            if ev:
                events.append(ev)
    return events


def _extract_from_year_article(html: str, month_name: str) -> list[dict]:
    """Year article (e.g. '2001') — find Events h2, then the month's h3 section."""
    soup = BeautifulSoup(html, "html.parser")
    for span in soup.find_all("span", class_="mw-editsection"):
        span.decompose()

    events    = []
    in_events = False
    in_month  = False

    for el in soup.find_all(["h2", "h3", "h4", "ul", "ol"]):
        if el.name == "h2":
            heading   = el.get_text(" ", strip=True).lower()
            in_events = "event" in heading
            in_month  = False
        elif el.name in ("h3", "h4") and in_events:
            in_month = el.get_text(" ", strip=True).strip().lower() == month_name.lower()
        elif el.name in ("ul", "ol") and in_events and in_month:
            if el.find_parent("li"):
                continue
            for li in el.find_all("li", recursive=False):
                ev = _parse_li(li, "", month_name)
                if ev:
                    events.append(ev)

    return events


def _parse_li(li, context_date: str, month_name: str):
    text = li.get_text(" ", strip=True)
    if len(text) < 12:
        return None

    date = context_date
    body = text

    m = re.match(r"^(?:([A-Za-z]+)\s+)?(\d{1,2})\s*[–—\-]\s*", text)
    if m:
        month_part = m.group(1) or ""
        day        = m.group(2)
        date       = f"{month_part} {day}".strip() if month_part else f"{month_name} {day}"
        body       = text[m.end():].strip()

    if not body or len(body) < 8:
        return None

    links = _extract_links(li)
    return {
        "date":      date,
        "text":      body[:220] + ("…" if len(body) > 220 else ""),
        "full_text": body,
        "links":     links,
        "primary":   links[0] if links else None,
    }


def _extract_links(li) -> list[dict]:
    seen  = set()
    links = []
    for a in li.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("/wiki/"):
            continue
        slug = href[6:]
        if ":" in slug or slug in seen:
            continue
        seen.add(slug)
        title = a.get("title") or slug.replace("_", " ")
        links.append({"title": title, "path": href})
    return links


# ── Strategy 2: On This Day per-day ──────────────────────────────────────────

def _fetch_onthisday_month(month_name: str, year: str) -> list[dict]:
    """
    Fetch Wikipedia's 'On This Day' endpoint for every day in the month,
    keep only entries matching the requested year, then sort by day.
    Requests run in parallel so the full month fetches in ~2-3 s.
    """
    try:
        month_num = MONTHS.index(month_name) + 1
        year_int  = int(year)
    except (ValueError, IndexError):
        return []

    _, num_days = calendar.monthrange(year_int, month_num)

    def fetch_day(day: int) -> list[dict]:
        url = f"{WIKI_REST}/feed/onthisday/events/{month_num}/{day}"
        try:
            res  = requests.get(url, headers=HEADERS, timeout=10)
            if res.status_code != 200:
                return []
            data = res.json()
        except Exception:
            return []

        results = []
        for ev in data.get("events", []):
            if ev.get("year") != year_int:
                continue

            text  = ev.get("text", "").strip()
            pages = ev.get("pages", [])

            # Build links from associated Wikipedia pages
            links = []
            for p in pages:
                t = p.get("title", "")
                if t:
                    links.append({
                        "title": t,
                        "path":  f"/wiki/{t.replace(' ', '_')}",
                    })

            # Use the first page's thumbnail/extract as the synopsis source
            primary = links[0] if links else None

            results.append({
                "date":      f"{month_name} {day}",
                "text":      text[:220] + ("…" if len(text) > 220 else ""),
                "full_text": text,
                "links":     links,
                "primary":   primary,
            })
        return results

    all_events: list[dict] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(fetch_day, d): d for d in range(1, num_days + 1)}
        for future in as_completed(futures):
            all_events.extend(future.result())

    # Sort by day number
    all_events.sort(key=lambda e: int(e["date"].split()[-1]))
    return all_events


# ── Entry point ───────────────────────────────────────────────────────────────

def open_browser():
    webbrowser.open("http://127.0.0.1:5000")

if __name__ == "__main__":
    Timer(1.0, open_browser).start()
    app.run(debug=False, port=5000)
