"""One-off builder: turns the denhaag.com browser snapshot + Hoogtij participant info into
data/venues.json (the hand-editable venue list) and data/seed_events.json.

After the first run, edit data/venues.json directly. Re-running this OVERWRITES it.
Usage:  python scraper/build_venues.py [--force]
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from scrape import mk_event, norm  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SNAP = json.loads((Path(__file__).parent / "denhaag_snapshot.json").read_text(encoding="utf-8"))
SNAPSHOT_DATE = dt.date(2026, 12, 2)

SKIP = {"Bounce Valley Delft", "Inter-City"}  # trampoline park; nightclub

APPT = "No regular hours: open during Hoogtij nights, openings and by appointment."
# Hoogtij participants. hours=None → take from denhaag.com snapshot (matched by name).
HOOGTIJ = [
    # name, hoogtij slug, address, website, hours (dict) or None, note, aliases
    ("1646", "1646", None, "https://www.1646.nl/", None, "Open during exhibitions.", []),
    ("Atelier Ferron", "atelier-ferron", "Hoge Zand 3, 2512 EK, Den Haag", "http://atelierferron.nl",
     {"thu": "10:00 - 17:00", "fri": "10:00 - 17:00", "sat": "10:00 - 17:00"}, "Other days by appointment.", []),
    ("Billytown", "billytown-2-3", None, "https://www.billytown.org",
     {"fri": "13:00 - 18:00", "sat": "13:00 - 18:00", "sun": "13:00 - 18:00"}, "Gallery and bookshop hours.", []),
    ("Das Leben am Haverkamp", "das-leben-am-haverkamp", "Stille Veerkade 19, 2512 BE, Den Haag", "https://www.daslebenamhaverkamp.com/", {}, APPT, []),
    ("EnergieKas", "energiekas", "Helena van Doeverenplantsoen 3 (rooftop), 2512 ZB, Den Haag", "https://www.energiekas.nl/", {}, "Open when there is a programme.", []),
    ("Galerie Maurits van de Laar", "galerie-maurits-van-de-laar", None, "https://mauritsvandelaar.nl/", None, None, ["Gallery Maurits van de Laar"]),
    ("GRID", "grid", "Looijerstraat 2, 2512 CK, Den Haag", "http://www.nevermindthegrid.com", {}, APPT, ["[GRID]"]),
    ("Helicopter", "helicopter", "Paviljoensgracht 18, 2512 BP, Den Haag", "https://helicopter.studio/", {}, APPT, []),
    ("KG95", "kg95", "Prinsegracht 64, 2512 GB, Den Haag", None, {}, APPT, []),
    ("Maldoror Galerie", "8", "Wagenstraat 123, Den Haag", None, {}, APPT, []),
    ("Maldoror Studio", "maldoror-studio", "Wagenstraat 104B, 2512 AZ, Den Haag", None, {}, APPT, []),
    ("Nest", "nest", None, "https://www.nestruimte.nl/", None, "Open during exhibitions.", ["NEST"]),
    ("Nice Flaps", "nice-flaps", "Weimarstraat 1E, 2562 GM, Den Haag", None, {}, APPT, []),
    ("Page Not Found", "page-not-found", None, "https://page-not-found.nl/", None, None, []),
    ("Parterretrap", "parterretrap", "Kleine Veenkade 33, 2518 PJ, Den Haag", "https://parterretrap.nl", {}, "Open during exhibitions (usually Hoogtij nights) and by appointment.", []),
    ("Projektruimte WEST END", "projektruimte-west-end", "Westeinde 58, 2512 HE, Den Haag", None, {}, APPT, []),
    ("Refunc", "refunc", "Spui 229a, 2511 BP, Den Haag", "https://refunc.nl/", {}, "Travelling art interventions; check their site for where they are.", []),
    ("Rijksmuseum Meermanno", "rijksmuseum-huis-van-het-boek", None, None, None, None, ["Huis van het Boek"]),
    ("Ruimtevaart", "ruimtevaart", "Helena van Doeverenplantsoen 3 (plantsoen side), 2512 ZB, Den Haag", "http://www.stichting-ruimtevaart.nl/", {}, APPT, []),
    ("SoundHouse", "soundhouse", "De Constant Rebecqueplein 20B, 2518 RA, Den Haag", None, {}, APPT, []),
    ("Speechless Artspace", "speechless-artspace", "Elandstraat 40A, 2513 GT, Den Haag", None, {}, APPT, []),
    ("Stroom Den Haag", "stroom", None, "https://www.stroom.nl", None, None, []),
    ("The Balcony", "the-balcony", "Nieuwe Molstraat 14-A2, 2512 BK, Den Haag", "https://thebalconythehague.com", {}, APPT, []),
    ("The Grey Space", "the-grey-space", None, "https://thegreyspace.net/", {}, "Mostly open for events (see Explore).", ["The Grey Space in the Middle"]),
    ("Van Buul Gallery", "van-buul-gallery", "Denneweg 126, 2514 CL, Den Haag", "http://www.vanbuulgallery.com",
     {"thu": "12:00 - 18:00", "fri": "12:00 - 18:00", "sat": "12:00 - 18:00"}, "Also by appointment.", []),
    ("West Testforum", "west-denhaag", None, "https://www.westdenhaag.nl", None, None, ["Testforum", "West Den Haag Testforum"]),
    ("Dürst Britt & Mayhew", "durst-britt-mayhew-2", None, "https://durstbrittmayhew.com/", None, None, ["Z Dürst Britt & Mayhew", "Durst Britt & Mayhew"]),
]

ARTIST_RUN = {"1646", "Billytown", "Das Leben am Haverkamp", "EnergieKas", "GRID", "Helicopter", "KG95", "Nest",
              "Nice Flaps", "Page Not Found", "Parterretrap", "Projektruimte WEST END", "Refunc", "Ruimtevaart",
              "SoundHouse", "Speechless Artspace", "The Balcony", "The Grey Space", "Maldoror Galerie",
              "Maldoror Studio", "Heden", "TRIXIE", "Ateliercomplex De Besturing", "Bink36", "See Lab", "Quartair"}

DH_TYPE = {
    "exhibition": "exhibition", "music": "music", "classical music": "music", "clubbing": "music",
    "dance": "performance", "ballet": "performance", "cinema": "screening", "lecture/debate": "lecture",
    "literatuur": "lecture", "guided tours": "tour", "excursions": "tour", "workshops": "workshop",
    "youth": "workshop", "culinary": "event", "sports": "event", "cultuur": "event", "other": "event",
}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def slug(s):
    s = s.lower().replace("&", "and").replace("ü", "u").replace("ë", "e").replace("é", "e")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def dmy(d, mon, y=None):
    mo = MONTHS[mon[:3].lower()]
    if not y:
        y = SNAPSHOT_DATE.year if mo >= SNAPSHOT_DATE.month - 1 else SNAPSHOT_DATE.year + 1
    return dt.date(int(y), mo, int(d)).isoformat()


def parse_dh_event(text):
    cats = sorted(DH_TYPE, key=len, reverse=True)
    m = re.search(r"\b(" + "|".join(re.escape(c) for c in cats) + r")\b", text, re.I)
    if not m:
        return None
    head, rest = text[: m.start()].strip(), text[m.end():].strip()
    typ = DH_TYPE[m.group(1).lower()]
    tm = re.search(r"\b(\d{2}:\d{2})(?:\s*-\s*(\d{2}:\d{2}))?", rest)
    if not tm:
        return None
    title = rest[: tm.start()].strip(" -–")
    time_ = f"{tm.group(1)}-{tm.group(2)}" if tm.group(2) else tm.group(1)
    tail = rest[tm.end():].strip()
    full = re.search(r"\w{3} (\d{1,2}) (\w+) (\d{4})(?: – \w{3} (\d{1,2}) (\w+) (\d{4}))?$", tail)
    if full:
        price = tail[: full.start()].strip()
        start = dmy(*full.group(1, 2, 3))
        end = dmy(*full.group(4, 5, 6)) if full.group(4) else start
    else:
        price = tail
        dates = re.findall(r"(\d{1,2}) ([A-Za-z]+)(?: (\d{4}))?", head)
        if not dates:
            return None
        start = dmy(*dates[0])
        end = dmy(*dates[-1])
        if end < start:  # "3 Dec - 3 Jan" without year
            end = dmy(dates[-1][0], dates[-1][1], SNAPSHOT_DATE.year + 1)
    price = price.replace("€", "").strip()
    if re.fullmatch(r"0,00", price):
        price = "Free"
    elif price and price != "Free":
        price = "€" + price
    return title, typ, start, end, time_, price or None


def main():
    out_path = ROOT / "data" / "venues.json"
    if out_path.exists() and "--force" not in sys.argv:
        sys.exit("data/venues.json exists; edit it by hand, or pass --force to overwrite.")
    by_norm = {norm(r[0]): r for r in SNAP}
    venues, seed, used = [], [], set()

    for name, hslug, addr, site, hours, note, aliases in HOOGTIJ:
        snap = None
        for n in [name, *aliases]:
            snap = by_norm.get(norm(n))
            if snap:
                break
        v = {
            "id": slug(name), "name": name,
            "kinds": ["artist-run"] if name in ARTIST_RUN else (["museum"] if snap and snap[1] == "museums" else ["gallery"]),
            "art": True,
            "address": addr or (snap[3] if snap else None),
            "website": site or (snap[4] if snap else None),
            "hours": hours if hours is not None else (snap[5] if snap else {}),
            "hours_note": note,
            "hoogtij": f"https://www.hoogtij.net/galerie/{hslug}/",
            "denhaag": f"https://denhaag.com/en/{snap[2]}" if snap else None,
            "aliases": aliases,
        }
        if snap:
            used.add(snap[0])
        venues.append(v)

    for r in SNAP:
        name, kinds, dslug, addr, site, hours, genre, _ = r
        if name in used or name in SKIP:
            continue
        ks = []
        if name in ARTIST_RUN:
            ks.append("artist-run")
        elif "museums" in kinds:
            ks.append("museum")
        if "galleries" in kinds and name not in ARTIST_RUN:
            ks.append("gallery")
        venues.append({
            "id": slug(name), "name": name, "kinds": ks or ["gallery"],
            "art": bool(genre and "Art" in genre) or "galleries" in kinds,
            "address": addr, "website": site, "hours": hours,
            "hours_note": None if hours else "Hours unknown — check the website.",
            "hoogtij": None, "denhaag": f"https://denhaag.com/en/{dslug}", "aliases": [],
        })

    vid = {v["id"]: v for v in venues}
    name_to_v = {}
    for v in venues:
        for n in [v["name"], *v["aliases"]]:
            name_to_v[norm(n)] = v
    for r in SNAP:
        v = name_to_v.get(norm(r[0]))
        if not v or r[0] in SKIP:
            continue
        for path, text in r[7]:
            p = parse_dh_event(text)
            if not p:
                print("  ? could not parse:", text[:80], file=sys.stderr)
                continue
            title, typ, start, end, time_, price = p
            url = path if path.startswith("http") else f"https://denhaag.com/en/calendar/{path}"
            e = mk_event(v, title, start, end, time_, url, "denhaag.com snapshot", type_=typ, price=price)
            seed.append(e)

    venues.sort(key=lambda v: v["name"].lower())
    assert len(vid) == len(venues), "duplicate venue ids"
    out_path.write_text(json.dumps(venues, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "data" / "seed_events.json").write_text(json.dumps(seed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(venues)} venues, {len(seed)} seed events")


if __name__ == "__main__":
    main()
