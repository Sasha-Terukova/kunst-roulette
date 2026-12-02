# Kunst Roulette

A personal phone app for art in The Hague:

1. **Randomise**: picks a random place that's open at the time you choose *and* has something on: a current exhibition, or a timed event that's running or starts within 90 minutes. It shows what's on and how long the place stays open. Places with a one-off event happening come up more often. Tap **✓ I went** to log the visit.
2. **Explore**: lists exhibitions and events, with one-off events (openings, talks, performances, screenings…) sorted first. You can filter by date, type and kind of venue, and there are web-search shortcuts for anything the app doesn't know about.
3. **Streak**: shows a calendar of your visits. The goal is at least **3 visits a week** (Mon–Sun), and your streak is the number of complete weeks in a row.

Plain HTML/JS, no build step. Visits are stored in the browser on your phone (use **Streak → Backup** to export them).

## Data

| File | What | Updated by |
|---|---|---|
| `data/venues.json` | ~95 venues: address, website, **opening hours**, kind | **You** (hand-edit) |
| `data/events.json` | exhibitions + events | GitHub Action, daily |
| `data/seed_events.json` | denhaag.com events snapshot (Dec 2026) | one-off; entries drop out after their end date |

Sources:
- **Hoogtij**: participating venues, their current exhibitions, and Hoogtij-night dates. On a Hoogtij night every participant counts as open 19:00–23:00.
- **Venue agenda pages** (`scraper/agenda.py`): a general reader that finds the event cards on an agenda page and reads title, date(s) and time in Dutch or English. An "opening on Sunday 6 December 15:30" line inside an exhibition card becomes its own Opening event. It currently covers Amare, Stroom, Nest, Page Not Found, The Grey Space, Haagse Kunstkring, Pulchri, TRIXIE, Billytown, Beelden aan Zee, Escher in het Paleis, Parterretrap, West, Kunstmuseum and Meermanno. To add a venue, give it an `agenda_url` in `venues.json`. If junk gets in, add `agenda_selector` (a CSS selector for one card) or `agenda_exclude` (a regex for items to drop, e.g. another location).
- **denhaag.com**: opening hours and an events snapshot, collected once in a browser. Their site blocks scripts, so the daily job doesn't scrape it.

### Editing a venue

```json
{
  "id": "stroom-den-haag",
  "name": "Stroom Den Haag",
  "kinds": ["gallery"],              // museum | gallery | artist-run | stage
  "art": true,                       // false = hidden when "Only art places" is on
  "hours": { "wed": "12:00 - 17:00", "thu": "12:00 - 17:00" },   // missing day = closed
  "hours_note": "Open during exhibitions.",
  "closed_dates": ["2026-12-25"],    // optional
  "agenda_url": "https://www.stroom.nl/agenda"                   // optional
}
```

Venues with `"hours": {}` (most artist-run spaces, Amare) only come up in the randomiser on Hoogtij nights or during a timed event. A venue with no known exhibition or event never comes up.

## Run locally

```powershell
python -m http.server 8000
```
Open http://localhost:8000. Refresh events with `python scraper/scrape.py`.

## Put it on your phone (free, GitHub Pages)

1. Create a GitHub repo (e.g. `kunst-roulette`) and push this folder to its `main` branch.
2. Repo **Settings → Pages**: Source **Deploy from a branch**, branch `main`, folder `/ (root)`.
3. Repo **Settings → Actions → General → Workflow permissions**: **Read and write**.
4. Open `https://<you>.github.io/kunst-roulette/` on your phone, then **Share → Add to Home Screen**.

The **Refresh events** workflow runs every morning; you can also start it by hand from the **Actions** tab.
