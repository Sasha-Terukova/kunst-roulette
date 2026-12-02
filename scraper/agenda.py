"""Generic agenda-page reader.

Most venue sites list their programme as a page of cards: a link to a detail page, a title, and a
date (Dutch or English, in many formats). This finds every same-site link on the agenda page, takes
the smallest surrounding block that contains a date, and reads title / dates / time from it.
An "opening on <date> <time>" line inside a card becomes its own one-off "Opening" event.

Per venue, in data/venues.json:
    "agenda_url": "https://…/agenda"     one URL or a list of URLs
    "agenda_selector": "article.event"   optional CSS selector for one item (skips the heuristic)
    "agenda_exclude": "Nieuwe Kerk"      optional regex; items whose text matches are dropped
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

MONTHS = {
    "jan": 1, "januari": 1, "january": 1, "feb": 2, "februari": 2, "february": 2, "mrt": 3, "maart": 3,
    "mar": 3, "march": 3, "apr": 4, "april": 4, "mei": 5, "may": 5, "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7, "aug": 8, "augustus": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "okt": 10, "oct": 10, "oktober": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
MON = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
YR = r"(?:\s+(\d{4}|['’]\d{2})\b)?"          # 2026 or ’26
DASH = r"\s*(?:-|–|—|t/m|tot en met|tot|until|through|thru|to|till)\s*"
WD = r"(?:(?:ma|di|wo|do|vr|za|zo|mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"

P_RANGE_TWO_MONTHS = re.compile(rf"\b(\d{{1,2}})\s+({MON}){YR}{DASH}{WD}(\d{{1,2}})\s+({MON}){YR}", re.I)
P_RANGE_SAME_MONTH = re.compile(rf"\b(\d{{1,2}}){DASH}{WD}(\d{{1,2}})\s+({MON}){YR}", re.I)
P_DMY_TEXT = re.compile(rf"\b(\d{{1,2}})\s+({MON}){YR}", re.I)
P_MDY_TEXT = re.compile(rf"\b({MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b,?(?:\s+(\d{{4}}))?", re.I)
P_RANGE_NUM = re.compile(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?" + DASH + r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
P_NUM = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2}|\d{2})\b")
P_ISO = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
ALL_DATE_PATS = (P_RANGE_TWO_MONTHS, P_RANGE_SAME_MONTH, P_RANGE_NUM, P_ISO, P_NUM, P_DMY_TEXT, P_MDY_TEXT)

HM = r"(\d{1,2})\s?[:.]\s?(\d{2})"
P_TIME_RANGE = re.compile(rf"\b{HM}\s*(?:u(?:ur)?\.?)?[\s,]*(?:-|–|—|tot|to|until)[\s,]*{HM}")
P_TIME = re.compile(rf"(?<![\d.:]){HM}(?![\d.:])\s*(?:u(?:ur)?\b|h\b)?")
P_TIME_PM = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", re.I)
P_OPENING = re.compile(r"\b(opening|vernissage)\b", re.I)


def _year_for(month: int, day: int, today: dt.date) -> int:
    """No year given: pick the year that puts the date nearest to today (past ~4 months or future)."""
    cand = dt.date(today.year, month, min(day, 28))
    if (today - cand).days > 120:
        return today.year + 1
    if (cand - today).days > 240:
        return today.year - 1
    return today.year


def _mk(d, m, y, today) -> dt.date | None:
    try:
        d, m = int(d), int(m)
        if isinstance(y, str):
            y = y.strip("'’ ")
        y = int(y) if y else _year_for(m, d, today)
        if y < 100:
            y += 2000
        return dt.date(y, m, d)
    except (ValueError, TypeError):
        return None


def _mon(s: str) -> int | None:
    return MONTHS.get(s.lower().rstrip("."))


def _match_dates(m: re.Match, pat, today) -> tuple[dt.date | None, dt.date | None]:
    g = m.groups()
    if pat is P_RANGE_TWO_MONTHS:
        d1, m1, y1, d2, m2, y2 = g
        e = _mk(d2, _mon(m2), y2, today)
        if not y1 and e:  # "12 dec – 3 jan 2027": start year from end year
            y1 = e.year - (1 if _mon(m1) > _mon(m2) else 0)
        return _mk(d1, _mon(m1), y1, today), e
    if pat is P_RANGE_SAME_MONTH:
        d1, d2, mo, y = g
        return _mk(d1, _mon(mo), y, today), _mk(d2, _mon(mo), y, today)
    if pat is P_RANGE_NUM:
        d1, m1, y1, d2, m2, y2 = g
        e = _mk(d2, m2, y2, today)
        return _mk(d1, m1, y1 or (e.year if e else None), today), e
    if pat is P_ISO:
        return _mk(g[2], g[1], g[0], today), None
    if pat is P_NUM:
        return _mk(g[0], g[1], g[2], today), None
    if pat is P_DMY_TEXT:
        return _mk(g[0], _mon(g[1]), g[2], today), None
    return _mk(g[1], _mon(g[0]), g[2], today), None  # P_MDY_TEXT


def find_dates(text: str, today: dt.date) -> tuple[dt.date, dt.date, int, int] | None:
    """Earliest date or date range in text → (start, end, match_start, match_end)."""
    best = None
    for pat in ALL_DATE_PATS:
        for m in pat.finditer(text):
            s, e = _match_dates(m, pat, today)
            if not s or (e and e < s):
                continue
            # prefer earlier position; at equal position prefer the longer (range) match
            key = (m.start(), -(m.end() - m.start()))
            if best is None or key < best[0]:
                best = (key, s, e or s, m.start(), m.end())
            break
    return best[1:] if best else None


def _strip_dates(text: str, today: dt.date | None = None) -> str:
    """Blank out real dates only (a regex hit like '00 – 11 dec' that isn't a valid date stays)."""
    today = today or dt.date.today()
    for pat in ALL_DATE_PATS:
        text = pat.sub(lambda m: " " * len(m.group(0)) if _match_dates(m, pat, today)[0] else m.group(0), text)
    return text


def find_time(text: str) -> str | None:
    text = _strip_dates(text)  # so "27.11.26" is not read as 27:11
    m = P_TIME_RANGE.search(text)
    if m:
        h1, m1, h2, m2 = map(int, m.groups())
        if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60:
            return f"{h1:02d}:{m1:02d}-{h2:02d}:{m2:02d}"
    for m in P_TIME.finditer(text):
        h, mi = int(m.group(1)), int(m.group(2))
        if 7 <= h < 24 and mi < 60 and mi % 5 == 0:
            return f"{h:02d}:{mi:02d}"
    m = P_TIME_PM.search(text)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
        return f"{h:02d}:{int(m.group(2) or 0):02d}"
    return None


SKIP_LINK = re.compile(r"/(tag|category|categorie|page|author|wp-content|feed|cart|shop|login|contact|nieuwsbrief|newsletter|press|pers)(/|$)|\.(jpe?g|png|pdf|webp|zip)$|[?&](lang|page)=", re.I)
JUNK_TITLE = re.compile(
    r"^(lees meer|lees verder|read more|read article|meer info|more info|info|discover|ontdek|bekijk|view|view more|"
    r"tickets?|koop.*|buy.*|press ?release|persbericht|floor ?plan|plattegrond|audio ?tour.*|download.*|"
    r"exhibitions?|tentoonstellingen|events?|evenementen|agenda|program(me|ma)?|activiteiten|activities|"
    r"current.*|upcoming.*|past.*|latest.*|now on view|nu te zien|binnenkort|"
    r"(mon|tues|wednes|thurs|fri|satur|sun)day|(maan|dins|woens|donder|vrij|zater|zon)dag|opening:?|→|›|»|\+)$",
    re.I)
OFFSITE = re.compile(r"\b(externe locatie|external location|off-?site|elders in de stad)\b", re.I)
# notices, members-only and admin items: not something to go to
NOT_AN_EVENT = re.compile(
    r"\b(closure|closed|gesloten|sluiting|openingstijden|opening hours|apply now|open call|vacature|vacancy|"
    r"voor (onze )?(leden|vrijwilligers)|members only|alleen voor leden|nieuwsbrief|newsletter)\b", re.I)
TRAIL_LABEL = re.compile(
    r"[\s\-–:|]*\b(gratis toegang|toegang gratis|free entry|free entrance|free admission|entree gratis|gratis|free|"
    r"uitverkocht|sold out|bijna uitverkocht|almost sold out|laatste kaarten|last tickets|volgeboekt|fully booked)\s*$", re.I)
# a category label repeated at the end ("Opening X … Opening") — only stripped when it already occurs earlier
TRAIL_CATEGORY = re.compile(r"[\s\-–:|]+(opening|exhibition|tentoonstelling|event|evenement|workshop|kinderworkshop|"
                            r"lezing|talk|performance|concert|screening)\s*$", re.I)
WEEKDAY_WORDS = (r"ma|di|wo|do|vr|za|zo|maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag|"
                 r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|monday|tuesday|wednesday|thursday|friday|saturday|sunday")
WEEKDAY_TAIL = re.compile(rf"(\b({WEEKDAY_WORDS})\b\.?)?[\s,|·:–—-]*$", re.I)


def clean_title(t: str | None, today: dt.date) -> str | None:
    """Cut a title at the first date it contains ("Opening X 11 dec 2026, 19:00 – …" → "Opening X");
    a date at the very start is dropped instead ("05.12.2026: Workshop" → "Workshop")."""
    if not t:
        return None
    t = re.sub(r"\s+", " ", t).strip()
    f = find_dates(t, today)
    if f:
        t = t[: f[2]] if f[2] > 3 else t[f[3]:].lstrip(" :|–—-,")
        t = re.sub(rf"^({WEEKDAY_WORDS})\b\.?\s*", "", t, flags=re.I) if f[2] <= 3 else t
    t = WEEKDAY_TAIL.sub("", t).strip()
    # trailing status / price labels that sites put inside the link ("… Opening Gratis toegang", "… - Uitverkocht")
    for _ in range(3):
        t2 = TRAIL_LABEL.sub("", t).strip()
        mc = TRAIL_CATEGORY.search(t2)
        if mc and re.search(rf"\b{re.escape(mc.group(1))}", t2[: mc.start()], re.I):
            t2 = t2[: mc.start()].strip()
        words = t2.split()
        if len(words) >= 3 and words[-1].lower() == words[-2].lower().strip("-–:"):  # "Kinderworkshop Kinderworkshop"
            t2 = " ".join(words[:-1])
        if t2 == t:
            break
        t = t2
    if len(t) < 3 or JUNK_TITLE.match(t):
        return None
    return t[:160]


def _slug_title(url: str) -> str | None:
    slug = urlparse(url).path.rstrip("/").split("/")[-1]
    slug = re.sub(r"-[a-z0-9]{4}$", "", slug)  # trailing ids like "-4mls"
    words = [w for w in re.split(r"[-_]+", slug) if w and not w.isdigit()]
    return " ".join(words).title() if len(words) >= 1 else None


def _title(block: Tag, link: Tag, url: str, today: dt.date) -> str | None:
    candidates = [h.get_text(" ", strip=True) for h in link.find_all(["h1", "h2", "h3", "h4", "h5"])]
    candidates.append(link.get_text(" ", strip=True) or link.get("title") or link.get("aria-label"))
    candidates += [h.get_text(" ", strip=True) for h in block.find_all(["h1", "h2", "h3", "h4", "h5", "strong"])]
    for c in candidates:
        t = clean_title(c, today)
        if t:
            return t
    return _slug_title(url)


def _block_for(a: Tag, today: dt.date) -> Tag | None:
    """Smallest ancestor of the link (≤10 levels, ≤900 chars of text) that contains a date."""
    node = a
    for _ in range(10):
        txt = node.get_text(" ", strip=True)
        if len(txt) > 900:
            return None
        if find_dates(txt, today):
            return node
        if node.parent is None or node.parent.name in ("body", "html", "main", "[document]"):
            return None
        node = node.parent
    return None


def _opening(txt: str, title: str, url: str, main_start: dt.date, today: dt.date) -> dict | None:
    """'… opening op zondag 6 december 15.30 uur …' inside an exhibition card → separate event."""
    for m in P_OPENING.finditer(txt):
        tail = txt[m.end(): m.end() + 90]
        f = find_dates(tail, today)
        if not f or f[2] > 45:
            continue
        s = f[0]
        if s < main_start - dt.timedelta(days=2):
            continue
        t = find_time(tail[f[3]: f[3] + 40]) or find_time(tail)
        name = title if P_OPENING.search(title) else f"Opening: {title}"
        return {"title": name, "start": s.isoformat(), "end": s.isoformat(), "time": t,
                "url": url, "context": txt[max(0, m.start() - 40): m.end() + 90], "type": "opening"}
    return None


def extract(html: str, page_url: str, today: dt.date, selector: str | None = None,
            exclude: str | None = None) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    for x in soup(["script", "style", "noscript", "header", "footer", "nav", "form", "svg"]):
        x.decompose()
    host = urlparse(page_url).netloc.replace("www.", "")
    excl = re.compile(exclude, re.I) if exclude else None
    blocks = []
    if selector:
        for b in soup.select(selector):
            a = b if b.name == "a" and b.get("href") else b.find("a", href=True)
            if a is not None:
                blocks.append((b, a))
    else:
        for a in soup.find_all("a", href=True):
            u = urljoin(page_url, a["href"]).split("#")[0]
            pu = urlparse(u)
            if pu.netloc.replace("www.", "") != host or SKIP_LINK.search(u) or u.rstrip("/") == page_url.rstrip("/"):
                continue
            b = _block_for(a, today)
            if b is not None:
                blocks.append((b, a))

    items, seen_url, seen_key, used_blocks = [], set(), set(), set()
    for block, a in blocks:
        u = urljoin(page_url, a["href"]).split("#")[0]
        # one item per card: other links in the same card (category, "press release", "more") are skipped
        if u in seen_url or id(block) in used_blocks:
            continue
        txt = block.get_text(" ", strip=True)
        if OFFSITE.search(txt) or (excl and excl.search(txt)):
            seen_url.add(u)
            continue
        f = find_dates(txt, today)
        title = _title(block, a, u, today)
        if not f or not title or NOT_AN_EVENT.search(title):
            continue
        key = (title.lower(), f[0])
        if key in seen_key:
            continue
        seen_url.add(u)
        seen_key.add(key)
        used_blocks.add(id(block))
        after = txt[f[3]: f[3] + 120]
        it = {"title": title, "start": f[0].isoformat(), "end": f[1].isoformat(),
              "time": find_time(after) or (find_time(txt) if f[0] == f[1] else None),
              "url": u, "context": txt[:400]}
        items.append(it)
        if f[0] != f[1]:
            op = _opening(txt, title, u, f[0], today)
            if op and (op["title"].lower(), op["start"]) not in seen_key:
                seen_key.add((op["title"].lower(), op["start"]))
                items.append(op)
    return items
