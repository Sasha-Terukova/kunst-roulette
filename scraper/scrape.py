"""Daily refresh of exhibitions and events for the Hague art app.

Reads the curated venue list (data/venues.json) and writes data/events.json.

Sources (all fetched with a plain, honest User-Agent):
  * Hoogtij programme + each participant's page  -> current exhibitions, Hoogtij nights
  * Each venue's `agenda_url` (or website)        -> schema.org Event JSON-LD, if the site publishes it
  * data/seed_events.json                         -> snapshot of denhaag.com events (collected by hand
                                                     in a browser); kept until their end date passes

Run:  python scraper/scrape.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agenda  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "HagueArtRandomiser/1.0 (personal, non-commercial; daily refresh)"
TODAY = dt.date.today()
session = requests.Session()
session.headers["User-Agent"] = UA

DUTCH_MONTHS = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7,
    "augustus": 8, "september": 9, "oktober": 10, "november": 11, "december": 12,
    "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "august": 8,
    "october": 10, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "mrt": 3,
}

# keyword -> type; first match wins, so order matters (most specific first)
TYPE_KEYWORDS = [
    ("opening", r"\b(opening|vernissage|launch|lancering|book presentation|boekpresentatie|finissage|closing party)\b"),
    ("performance", r"\b(performance|performances|perform|dans|dance|ballet|ndt|theater|theatre|voorstelling)\b"),
    ("lecture", r"\b(lecture|lezing|talk|artist talk|gesprek|symposium|debate|debat|panel|in conversation|poetry|poëzie)\b"),
    ("screening", r"\b(screening|film|filmavond|vertoning|cinema)\b"),
    ("music", r"\b(concert|concerts|lunchconcert\w*|live music|dj|listening session|sound ?walk|soundscape|"
              r"orkest|orchestra|symphon\w*|symfoni\w*|kwintet|quintet|kwartet|quartet|trio|jazz|klassiek\w*|"
              r"pop|folk|opera|recital|live)\b"),
    ("workshop", r"\b(workshop|masterclass|course|cursus|reading group|leesgroep|open atelier|open studio)\b"),
    ("tour", r"\b(rondleiding\w*|guided tour|tour of|walk|wandeling|stadswandeling)\b"),
]
DESC_TYPES_SKIP = {"opening", "tour"}  # descriptions mention "opening hours", "Europe Tour" etc.


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get(url: str, delay: float = 1.0) -> str | None:
    time.sleep(delay)
    try:
        r = session.get(url, timeout=(8, 15))
        if r.status_code != 200:
            log("  !", r.status_code, url)
            return None
        r.encoding = r.encoding or "utf-8"
        return r.text
    except requests.RequestException as e:
        log("  !", type(e).__name__, url)
        return None


def norm(s: str) -> str:
    s = s.lower().replace("&", "and")
    s = re.sub(r"[\[\]().,'’]", "", s)
    s = re.sub(r"\b(den haag|the hague|galerie|gallery|museum)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


STOP = {"the", "a", "an", "of", "and", "de", "het", "een", "van", "en", "in", "on", "at", "x", "-", "–"}


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9à-ÿ]+", s.lower()) if w not in STOP and len(w) > 1}


def classify(title: str, desc: str = "", start: str | None = None, end: str | None = None) -> str:
    """Title keywords decide first. The description only helps single-day items, and never for
    words it often uses loosely ("opening hours", "on tour"). Multi-day items default to exhibition."""
    tl, dl = title.lower(), desc[:300].lower()
    single = bool(start and end and start == end)
    for t, pat in TYPE_KEYWORDS:
        if re.search(pat, tl):
            return t
    if single:
        for t, pat in TYPE_KEYWORDS:
            if t not in DESC_TYPES_SKIP and re.search(pat, dl):
                return t
        return "event"
    return "exhibition"


def is_one_off(t: str, start: str, end: str) -> bool:
    """Single-day things, or short non-exhibition programmes (a 2-day festival), count as one-off.
    A guided tour offered daily for months does not."""
    if start == end:
        return True
    try:
        span = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days
    except ValueError:
        return False
    return t not in ("exhibition",) and span <= 3


def event_id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def mk_event(venue, title, start, end=None, time_=None, url=None, source="", desc="", type_=None, price=None):
    end = end or start
    t = type_ or classify(title, desc, start, end)
    return {
        "id": event_id(venue["id"] if venue else "", title, start),
        "venue_id": venue["id"] if venue else None,
        "venue_name": venue["name"] if venue else None,
        "title": re.sub(r"\s+", " ", title).strip(),
        "type": t,
        "start": start,
        "end": end,
        "time": time_,
        "one_off": is_one_off(t, start, end),
        "url": url,
        "price": price,
        "description": re.sub(r"\s+", " ", desc).strip()[:400] or None,
        "source": source,
    }


# --------------------------------------------------------------------------- Hoogtij

def parse_dmy(s: str) -> str | None:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if not m:
        return None
    d, mo, y = map(int, m.groups())
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_dutch_date(s: str, default_year: int | None = None) -> str | None:
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\.?\s*(\d{4})?", s)
    if not m:
        return None
    d, mon, y = m.groups()
    mo = DUTCH_MONTHS.get(mon.lower())
    if not mo:
        return None
    y = int(y) if y else (default_year or TODAY.year)
    try:
        return dt.date(y, mo, int(d)).isoformat()
    except ValueError:
        return None


def scrape_hoogtij(venues_by_hoogtij: dict, venues_by_name: dict):
    events, nights, discovered = [], [], []
    html = get("https://www.hoogtij.net/programma/", 0)
    if not html:
        return events, nights, discovered
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n", strip=True)

    # Hoogtij nights: "HOOGTIJ#88 12 Maart 2027" on the edition pages; programme shows the next one.
    m = re.search(r"HOOGTIJ\s*#\s*(\d+).*?(\d{1,2}\s+[A-Za-z]+)\s+(\d{1,2})[:.](\d{2})\s*-\s*(\d{1,2})[:.](\d{2})", text, re.S | re.I)
    edition_pages = {a["href"] for a in soup.find_all("a", href=True) if re.search(r"hoogtij\.net/hoogtij-?\d", a["href"])}
    participant_links = [a["href"] for a in soup.find_all("a", href=True) if "/galerie/" in a["href"]]

    if m:
        num, daymon, h1, m1, h2, m2 = m.groups()
        date = parse_dutch_date(daymon, TODAY.year)
        if date and dt.date.fromisoformat(date) < TODAY - dt.timedelta(days=200):
            date = parse_dutch_date(daymon, TODAY.year + 1)
        if date:
            nights.append({"edition": int(num), "date": date, "time": f"{int(h1):02d}:{m1}-{int(h2):02d}:{m2}",
                           "url": "https://www.hoogtij.net/programma/"})

    # upcoming dates listed on the latest edition page ("HOOGTIJ#88 12 Maart 2027")
    latest = get("https://www.hoogtij.net/archief/")
    if latest:
        a = BeautifulSoup(latest, "lxml").find("a", href=re.compile(r"hoogtij\.net/hoogtij-?\d"))
        if a:
            ed = get(a["href"])
            if ed:
                et = BeautifulSoup(ed, "lxml").get_text("\n", strip=True)
                # the page runs number and date together ("HOOGTIJ#8812 Maart 2027"), so match lazily
                for num, d in re.findall(r"HOOGTIJ\s*#\s*(\d{2,3}?)\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", et, re.I):
                    date = parse_dutch_date(d)
                    if date and not any(n["edition"] == int(num) for n in nights):
                        nights.append({"edition": int(num), "date": date, "time": "19:00-23:00",
                                       "url": a["href"]})

    participants = []
    for link in dict.fromkeys(participant_links):
        page = get(link)
        if not page:
            continue
        s = BeautifulSoup(page, "lxml")
        h1 = s.find("h1")
        name = h1.get_text(strip=True) if h1 else link.rstrip("/").split("/")[-1]
        venue = venues_by_hoogtij.get(link.rstrip("/")) or venues_by_name.get(norm(name))
        site = None
        wd = s.select_one(".web-details a[href]")
        if wd and "facebook" not in wd["href"] and "instagram" not in wd["href"]:
            site = wd["href"]
        addr_el = s.select_one(".wpsl-location-address")
        addr = ", ".join(x.get_text(strip=True) for x in addr_el.find_all("span")) if addr_el else None
        if not venue:
            discovered.append({"name": name, "hoogtij": link, "website": site, "address": addr})
            log("  + new Hoogtij venue (add it to venues.json):", name)
            continue
        participants.append(venue["id"])
        for li in s.select("li.expo"):
            dates = li.select_one(".date")
            title_el = li.find("h2")
            if not dates or not title_el:
                continue
            parts = dates.get_text(" ", strip=True).split("•")
            start = parse_dmy(parts[0])
            end = parse_dmy(parts[-1]) if len(parts) > 1 else start
            if not start:
                continue
            desc = li.select_one(".expo-content")
            events.append(mk_event(venue, title_el.get_text(" ", strip=True), start, end, url=link,
                                   source="hoogtij", desc=desc.get_text(" ", strip=True) if desc else ""))
    for n in nights:
        n["venue_ids"] = participants
    return events, nights, discovered


# --------------------------------------------------------------------------- JSON-LD events

def _iter_ld(obj):
    if isinstance(obj, list):
        for x in obj:
            yield from _iter_ld(x)
    elif isinstance(obj, dict):
        yield obj
        for k in ("@graph", "itemListElement", "item", "subEvent", "event", "events"):
            if k in obj:
                yield from _iter_ld(obj[k])


def _ld_date(v):
    if not v:
        return None, None
    v = str(v)
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?", v)
    return (m.group(1), m.group(2)) if m else (None, None)


def scrape_venue_site(venue) -> list:
    """Agenda pages (generic card reader + JSON-LD) when `agenda_url` is set, else JSON-LD on the homepage."""
    urls = venue.get("agenda_url") or venue.get("website")
    if not urls:
        return []
    urls = urls if isinstance(urls, list) else [urls]
    out = []
    for url in urls:
        html = get(url)
        if not html:
            continue
        out += jsonld_events(venue, html, url)
        if venue.get("agenda_url"):
            for it in agenda.extract(html, url, TODAY, venue.get("agenda_selector"), venue.get("agenda_exclude")):
                out.append(mk_event(venue, it["title"], it["start"], it["end"], it["time"], it["url"],
                                    "venue agenda", it["context"], type_=it.get("type")))
    return out


def jsonld_events(venue, html: str, url: str) -> list:
    out = []
    soup = BeautifulSoup(html, "lxml")
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for o in _iter_ld(data):
            t = o.get("@type")
            types = t if isinstance(t, list) else [t]
            if not any(isinstance(x, str) and x.endswith("Event") for x in types):
                continue
            name = o.get("name")
            sd, st = _ld_date(o.get("startDate"))
            ed, et = _ld_date(o.get("endDate"))
            if not name or not sd:
                continue
            tm = f"{st}-{et}" if st and et and sd == (ed or sd) else st
            ev_url = o.get("url")
            if isinstance(ev_url, str):
                ev_url = urljoin(url, ev_url)
            out.append(mk_event(venue, name, sd, ed or sd, tm, ev_url or url, "website",
                                str(o.get("description") or "")))
    return out


# --------------------------------------------------------------------------- main

def main():
    venues = json.loads((DATA / "venues.json").read_text(encoding="utf-8"))
    by_hoogtij = {v["hoogtij"].rstrip("/"): v for v in venues if v.get("hoogtij")}
    by_name = {}
    for v in venues:
        for n in [v["name"], *v.get("aliases", [])]:
            by_name[norm(n)] = v

    all_events = []
    log("Hoogtij …")
    hz, nights, discovered = scrape_hoogtij(by_hoogtij, by_name)
    all_events += hz
    log(f"  {len(hz)} exhibitions, {len(nights)} Hoogtij nights")

    log("Venue websites (agenda pages + JSON-LD) …")
    for v in venues:
        if v.get("skip_jsonld") and not v.get("agenda_url"):
            continue
        evs = [e for e in scrape_venue_site(v) if e["end"] >= TODAY.isoformat()]
        if evs or v.get("agenda_url"):
            log(f"  {v['name']}: {len(evs)}")
        all_events += evs

    seed_file = DATA / "seed_events.json"
    if seed_file.exists():
        seed = json.loads(seed_file.read_text(encoding="utf-8"))
        all_events += seed
        log(f"Seed snapshot: {len(seed)}")

    # Drop past events; merge duplicates from different sources (same venue, one title a prefix of the
    # other — "Universal Language" vs "Universal Language - <artists>" — and overlapping dates).
    # Sources are listed most-trusted first (Hoogtij, venue agenda, snapshot), so the first record wins.
    keep = []
    for e in all_events:
        if e["end"] < TODAY.isoformat():
            continue
        t = norm(e["title"])
        dup = None
        for p in keep:
            if p["venue_id"] != e["venue_id"] or p["one_off"] != e["one_off"]:
                continue
            pt = norm(p["title"])
            short = min(len(t), len(pt))
            same_title = pt == t or (short >= 10 and (pt.startswith(t) or t.startswith(pt)))
            if not same_title and not e["one_off"]:
                # word-level: "Kathy Acker" ⊂ "Blood, Guts, and Anarchy - The Work of Kathy Acker",
                # "Weekend - Julie Peeters" = "Julie Peeters - Weekend"
                a, b = _words(t), _words(pt)
                small, big = (a, b) if len(a) <= len(b) else (b, a)
                same_title = len(small) >= 2 and small <= big
            overlap = p["start"] <= e["end"] and e["start"] <= p["end"]
            if same_title and (overlap if not e["one_off"] else p["start"] == e["start"]):
                dup = p
                break
        if dup:
            for k, val in e.items():
                if not dup.get(k) and val:
                    dup[k] = val
            continue
        keep.append(e)
    keep.sort(key=lambda e: (e["start"], e["title"]))

    out = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "hoogtij_nights": nights,
        "events": keep,
        "discovered_venues": discovered,
    }
    (DATA / "events.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"Wrote {len(keep)} events → data/events.json")


if __name__ == "__main__":
    main()
