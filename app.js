/* Kunst Roulette — random open art place in The Hague + weekly visit streak. */
"use strict";

const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const WEEK_GOAL = 3;
const KIND_LABEL = { museum: "Museums", gallery: "Galleries", "artist-run": "Artist-run", stage: "Music & dance" };
const KIND_SINGULAR = { museum: "Museum", gallery: "Gallery", "artist-run": "Artist-run space", stage: "Music & dance venue" };
const TYPE_LABEL = {
  opening: "Opening", lecture: "Talk / lecture", performance: "Performance", screening: "Screening",
  music: "Music", workshop: "Workshop", tour: "Tour", event: "Event", exhibition: "Exhibition",
};
const STORE_KEY = "kr.visits.v1";
const PREF_KEY = "kr.prefs.v1";

let VENUES = [], EVENTS = [], NIGHTS = [], GENERATED = null;
const byId = new Map();

/* ---------------------------------------------------------------- storage */
const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; } catch { return fallback; }
  },
  set(key, val) { try { localStorage.setItem(key, JSON.stringify(val)); } catch { /* private mode */ } },
};
let visits = store.get(STORE_KEY, []);
let prefs = Object.assign({ kinds: Object.keys(KIND_LABEL), unvisited: false, minLeft: 45, artOnly: true }, store.get(PREF_KEY, {}));
// kinds added in a later version start switched on, even for saved preferences
for (const k of Object.keys(KIND_LABEL)) {
  if (!(prefs.seenKinds || []).includes(k) && !prefs.kinds.includes(k)) prefs.kinds.push(k);
}
prefs.seenKinds = Object.keys(KIND_LABEL);
const saveVisits = () => store.set(STORE_KEY, visits);
const savePrefs = () => store.set(PREF_KEY, prefs);

/* ---------------------------------------------------------------- date helpers */
const pad = (n) => String(n).padStart(2, "0");
const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
const fromMin = (m) => `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`;
const parseISO = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
function mondayOf(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; }
function addDays(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return x; }
function fmtDate(s) {
  return parseISO(s).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}
function fmtRange(a, b) {
  if (a === b) return fmtDate(a);
  const o = { day: "numeric", month: "short" };
  return `${parseISO(a).toLocaleDateString("en-GB", o)} – ${parseISO(b).toLocaleDateString("en-GB", { ...o, year: "numeric" })}`;
}
function localInputValue(d) { return `${isoDate(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`; }

/* ranges like "12:00 - 17:00" or "10:00 - 12:00, 13:00 - 17:00" → [[720,1020],...] */
function parseRanges(str) {
  if (!str) return [];
  const out = [];
  for (const m of String(str).matchAll(/(\d{1,2})[:.](\d{2})\s*[-–]\s*(\d{1,2})[:.](\d{2})/g)) {
    let a = +m[1] * 60 + +m[2], b = +m[3] * 60 + +m[4];
    if (b <= a) b += 24 * 60; // past midnight
    out.push([a, b]);
  }
  // a lone start time ("20:00") — assume the event runs about two hours
  if (!out.length) {
    const m = String(str).match(/^\s*(\d{1,2})[:.](\d{2})\s*$/);
    if (m) { const a = +m[1] * 60 + +m[2]; out.push([a, a + 120]); }
  }
  return out;
}

/* Opening ranges for venue on a date (regular hours, plus Hoogtij nights and timed one-off events). */
function openRangesFor(venue, date) {
  const ds = isoDate(date);
  const ranges = [...parseRanges(venue.hours?.[DAYS[date.getDay()]])];
  if (venue.closed_dates?.includes(ds)) return [];
  for (const n of NIGHTS) if (n.date === ds && n.venue_ids?.includes(venue.id)) ranges.push(...parseRanges(n.time));
  for (const e of eventsAt(venue.id)) {
    if (e.one_off && e.time && e.start <= ds && e.end >= ds) ranges.push(...parseRanges(e.time));
  }
  return ranges;
}
/* Returns closing minute if open at `date` (merging overlapping ranges), else null. */
function openUntil(venue, date) {
  const t = date.getHours() * 60 + date.getMinutes();
  const rs = openRangesFor(venue, date).sort((a, b) => a[0] - b[0]);
  let end = null;
  for (const [a, b] of rs) {
    if (end === null ? (a <= t && t < b) : a <= end) end = Math.max(end ?? 0, b);
  }
  // also handle a range from yesterday running past midnight
  if (end === null) {
    const y = addDays(date, -1);
    for (const [a, b] of parseRanges(venue.hours?.[DAYS[y.getDay()]])) if (b > 1440 && t < b - 1440) end = b - 1440;
  }
  return end;
}

/* ---------------------------------------------------------------- data */
const evByVenue = new Map();
function eventsAt(id) { return evByVenue.get(id) || []; }

async function loadData() {
  const [v, e] = await Promise.all([
    fetch("data/venues.json", { cache: "no-cache" }).then((r) => r.json()),
    fetch("data/events.json", { cache: "no-cache" }).then((r) => r.json()).catch(() => ({ events: [], hoogtij_nights: [] })),
  ]);
  VENUES = v;
  EVENTS = e.events || [];
  NIGHTS = e.hoogtij_nights || [];
  GENERATED = e.generated;
  VENUES.forEach((x) => byId.set(x.id, x));
  for (const ev of EVENTS) {
    if (!ev.venue_id) continue;
    if (!evByVenue.has(ev.venue_id)) evByVenue.set(ev.venue_id, []);
    evByVenue.get(ev.venue_id).push(ev);
  }
}

/* ---------------------------------------------------------------- UI helpers */
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function toast(msg, actionLabel, onAction) {
  const t = $("#toast"); t.textContent = msg;
  if (actionLabel) {
    const b = Object.assign(document.createElement("button"), { type: "button", textContent: actionLabel, className: "toast-action" });
    b.addEventListener("click", () => { onAction(); t.classList.remove("show"); });
    t.appendChild(b);
  }
  t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), actionLabel ? 5000 : 2400);
}
function chip(label, pressed, onClick, extra = "") {
  const b = document.createElement("button");
  b.type = "button"; b.className = "chip " + extra; b.textContent = label;
  b.setAttribute("aria-pressed", String(!!pressed));
  b.addEventListener("click", onClick);
  return b;
}
function mapsLink(v) { return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(v.name + ", " + (v.address || "Den Haag"))}`; }
function visitedCount(id) { return visits.filter((x) => x.venue_id === id).length; }

/* ---------------------------------------------------------------- tabs */
document.querySelectorAll(".tabbar button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll(".tabbar button").forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b); });
    document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + b.dataset.tab));
    if (b.dataset.tab === "explore") renderExplore();
    if (b.dataset.tab === "streak") renderStreak();
    window.scrollTo({ top: 0 });
  })
);

/* ================================================================ RANDOMISER */
function randWhen() { const v = $("#randWhen").value; return v ? new Date(v) : new Date(); }
function setNow() { $("#randWhen").value = localInputValue(new Date()); updateRandHint(); }

function openCandidates(when) {
  const out = [];
  const t = when.getHours() * 60 + when.getMinutes();
  for (const v of VENUES) {
    if (!v.kinds?.some((k) => prefs.kinds.includes(k))) continue;
    if (prefs.artOnly && !v.art) continue;
    const until = openUntil(v, when);
    if (until === null) continue;
    if (until - t < prefs.minLeft) continue;
    // only places where there is actually something to see or do at that time
    if (!currentShows(v, when).length) continue;
    out.push({ v, until });
  }
  return out;
}
/* What's on at venue v at moment `when`: ongoing exhibitions, plus timed one-off events that are running
   or start within the next 90 minutes. A talk at 20:00 doesn't make a gallery worth a visit at 14:00. */
function currentShows(v, when) {
  const ds = isoDate(when), t = when.getHours() * 60 + when.getMinutes();
  return eventsAt(v.id)
    .filter((e) => {
      if (e.start > ds || e.end < ds) return false;
      if (!e.one_off || !e.time) return true;
      const r = parseRanges(e.time)[0];
      return !r || (r[0] - 90 <= t && t < r[1]);
    })
    .sort((a, b) => (b.one_off - a.one_off) || a.start.localeCompare(b.start));
}
function upcomingAt(v, when) {
  const ds = isoDate(when), lim = isoDate(addDays(when, 14));
  return eventsAt(v.id).filter((e) => e.one_off && e.start > ds && e.start <= lim).sort((a, b) => a.start.localeCompare(b.start));
}

function updateRandHint() {
  const n = openCandidates(randWhen()).length;
  $("#randHint").textContent = n
    ? `${n} place${n === 1 ? "" : "s"} open with something on at that time.`
    : "Nowhere open with something on then (with these options). Try another time.";
}

let lastPick = null;
function randomise() {
  const when = randWhen();
  let cands = openCandidates(when);
  const btn = $("#randBtn");
  btn.classList.remove("rolling"); void btn.offsetWidth; btn.classList.add("rolling");
  if (!cands.length) { $("#randResult").innerHTML = `<div class="card empty">Nothing open at ${fromMin(when.getHours() * 60 + when.getMinutes())} on ${fmtDate(isoDate(when))}.<br>Try another time, or widen the options.</div>`; return; }
  if (cands.length > 1 && lastPick) cands = cands.filter((c) => c.v.id !== lastPick);
  // weights: a one-off event happening now ×3 (openings, talks…), unvisited ×3 when preferred
  const weights = cands.map(({ v }) => {
    let w = 1;
    if (currentShows(v, when).some((e) => e.one_off)) w *= 3;
    if (prefs.unvisited && !visitedCount(v.id)) w *= 3;
    return w;
  });
  let r = Math.random() * weights.reduce((a, b) => a + b, 0), i = 0;
  while ((r -= weights[i]) > 0) i++;
  const { v, until } = cands[i];
  lastPick = v.id;
  renderResult(v, until, when);
}

function renderResult(v, until, when) {
  const t = when.getHours() * 60 + when.getMinutes();
  const left = until - t;
  const shows = currentShows(v, when);
  const upcoming = upcomingAt(v, when);
  const isNow = Math.abs(when - new Date()) < 15 * 60 * 1000;
  const leftTxt = left >= 60 ? `${Math.floor(left / 60)} h ${left % 60 ? (left % 60) + " min" : ""}` : `${left} min`;
  const night = NIGHTS.find((n) => n.date === isoDate(when) && n.venue_ids?.includes(v.id));
  const visited = visitedCount(v.id);

  const showHtml = shows.length
    ? shows.map((e) => `
      <div class="expo">
        <span class="badge ${e.one_off ? "one" : ""}">${esc(TYPE_LABEL[e.type] || e.type)}</span>
        <strong>${esc(e.title)}</strong>
        <div class="meta">${e.one_off ? fmtDate(e.start) + (e.time ? " · " + esc(e.time) : "") : "until " + fmtDate(e.end)}${e.price ? " · " + esc(e.price) : ""}
        ${e.url ? ` · <a href="${esc(e.url)}" target="_blank" rel="noopener">info</a>` : ""}</div>
      </div>`).join("")
    : `<div class="expo"><div class="meta">No exhibition info found in the app's sources. Check the <a href="${esc(v.website || v.denhaag || "#")}" target="_blank" rel="noopener">website</a> to see what's on.</div></div>`;
  const upHtml = upcoming.length
    ? `<div class="expo"><div class="meta"><b>Coming up here:</b> ${upcoming.slice(0, 3).map((e) => `${esc(e.title)} (${fmtDate(e.start)})`).join("; ")}</div></div>` : "";

  $("#randResult").innerHTML = `
    <article class="card result">
      <div class="eyebrow">${(v.kinds || []).map((k) => esc(KIND_SINGULAR[k] || k)).join(" · ")}${visited ? ` · <span class="visited-tag">visited ${visited}×</span>` : ""}</div>
      <h2>${esc(v.name)}</h2>
      <div class="addr">${esc(v.address || "")}</div>
      <div class="open-badge ${left < 60 ? "soon" : ""}">Open until ${fromMin(until)}${isNow ? ` — ${leftTxt.trim()} left` : ""}</div>
      ${night ? `<div class="meta"><span class="badge one">Hoogtij #${night.edition}</span> art-route night, ${esc(night.time)}</div>` : ""}
      ${v.hours_note ? `<div class="hint">${esc(v.hours_note)}</div>` : ""}
      ${showHtml}${upHtml}
      <div class="actions">
        <button class="btn ok" id="doneBtn" type="button">✓ I went</button>
        <button class="btn" id="againBtn" type="button">↻ Another</button>
        <a class="btn" href="${mapsLink(v)}" target="_blank" rel="noopener">Directions</a>
        ${v.website ? `<a class="btn" href="${esc(v.website)}" target="_blank" rel="noopener">Website</a>` : ""}
      </div>
    </article>`;
  $("#doneBtn").addEventListener("click", () => logVisit(v.id, shows[0]?.title || "", isoDate(when)));
  $("#againBtn").addEventListener("click", randomise);
}

function renderRandOptions() {
  const box = $("#randKinds"); box.innerHTML = "";
  for (const k of Object.keys(KIND_LABEL)) {
    box.appendChild(chip(KIND_LABEL[k], prefs.kinds.includes(k), (e) => {
      prefs.kinds = prefs.kinds.includes(k) ? prefs.kinds.filter((x) => x !== k) : [...prefs.kinds, k];
      if (!prefs.kinds.length) prefs.kinds = [k];
      savePrefs(); renderRandOptions(); updateRandHint();
    }));
  }
  $("#randUnvisited").checked = prefs.unvisited;
  $("#randArtOnly").checked = prefs.artOnly;
  $("#randMinLeft").value = String(prefs.minLeft);
}
$("#randUnvisited").addEventListener("change", (e) => { prefs.unvisited = e.target.checked; savePrefs(); });
$("#randArtOnly").addEventListener("change", (e) => { prefs.artOnly = e.target.checked; savePrefs(); updateRandHint(); });
$("#randMinLeft").addEventListener("change", (e) => { prefs.minLeft = +e.target.value; savePrefs(); updateRandHint(); });
$("#randWhen").addEventListener("change", updateRandHint);
$("#randNow").addEventListener("click", setNow);
$("#randBtn").addEventListener("click", randomise);

/* ================================================================ VISITS / STREAK */
function logVisit(venue_id, title, date) {
  const v = byId.get(venue_id);
  if (visits.some((x) => x.venue_id === venue_id && x.date === date)) { toast("Already logged for that day"); return; }
  visits.push({ id: crypto.randomUUID?.() || String(Date.now()), venue_id, venue_name: v?.name || venue_id, title, date, logged: new Date().toISOString() });
  saveVisits();
  renderWeekPill();
  const wk = weekCount(mondayOf(parseISO(date)));
  toast(wk >= WEEK_GOAL ? `Logged! ${wk} this week — goal reached 🎉` : `Logged! ${wk}/${WEEK_GOAL} this week`);
  if ($("#tab-streak").classList.contains("active")) renderStreak();
}
function weekCount(monday) {
  const a = isoDate(monday), b = isoDate(addDays(monday, 6));
  return visits.filter((x) => x.date >= a && x.date <= b).length;
}
function streakInfo() {
  const thisMon = mondayOf(new Date());
  const cur = weekCount(thisMon);
  let streak = 0, m = addDays(thisMon, -7);
  while (weekCount(m) >= WEEK_GOAL) { streak++; m = addDays(m, -7); }
  if (cur >= WEEK_GOAL) streak++;
  // best streak
  let best = 0, run = 0;
  if (visits.length) {
    const first = mondayOf(parseISO(visits.map((x) => x.date).sort()[0]));
    for (let w = first; w <= thisMon; w = addDays(w, 7)) {
      if (weekCount(w) >= WEEK_GOAL) { run++; best = Math.max(best, run); } else if (w < thisMon) run = 0;
    }
  }
  return { cur, streak, best: Math.max(best, streak) };
}
function renderWeekPill() {
  const { cur, streak } = streakInfo();
  const p = $("#weekPill");
  p.classList.toggle("done", cur >= WEEK_GOAL);
  const dots = Array.from({ length: Math.max(WEEK_GOAL, cur) }, (_, i) => `<span class="dot ${i < cur ? "on" : ""}"></span>`).join("");
  p.innerHTML = `<span class="dots">${dots}</span>${streak ? `🔥${streak}` : ""}`;
}

let calMonth = (() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); })();
function renderStreak() {
  const { cur, streak, best } = streakInfo();
  const daysLeft = 7 - ((new Date().getDay() + 6) % 7);
  $("#stats").innerHTML = `
    <div class="stat ${cur >= WEEK_GOAL ? "hot" : ""}"><b>${cur}/${WEEK_GOAL}</b><span>this week${cur < WEEK_GOAL ? ` · ${daysLeft}d left` : " ✓"}</span></div>
    <div class="stat hot"><b>${streak}</b><span>week streak 🔥</span></div>
    <div class="stat"><b>${best}</b><span>best streak · ${visits.length} visits</span></div>`;

  $("#calTitle").textContent = calMonth.toLocaleDateString("en-GB", { month: "long", year: "numeric" });
  const cal = $("#cal"); cal.innerHTML = "";
  ["M", "T", "W", "T", "F", "S", "S", "wk"].forEach((d) => cal.insertAdjacentHTML("beforeend", `<div class="dow">${d}</div>`));
  const counts = {};
  visits.forEach((x) => (counts[x.date] = (counts[x.date] || 0) + 1));
  const today = isoDate(new Date());
  let d = mondayOf(calMonth);
  const end = new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 0);
  while (d <= end) {
    const mon = d;
    for (let i = 0; i < 7; i++) {
      const ds = isoDate(d), n = counts[ds] || 0;
      const vs = visits.filter((x) => x.date === ds).map((x) => x.venue_name).join(", ");
      cal.insertAdjacentHTML("beforeend",
        `<div class="day ${d.getMonth() !== calMonth.getMonth() ? "out" : ""} ${ds === today ? "today" : ""} ${n ? "has" : ""}" ${vs ? `title="${esc(vs)}"` : ""}>${d.getDate()}${n > 1 ? `<span class="n">×${n}</span>` : ""}</div>`);
      d = addDays(d, 1);
    }
    const wc = weekCount(mon);
    cal.insertAdjacentHTML("beforeend", `<div class="wk ${wc >= WEEK_GOAL ? "done" : ""}">${wc >= WEEK_GOAL ? "✓" : wc ? wc + "/" + WEEK_GOAL : ""}</div>`);
  }

  const list = $("#visitList");
  const sorted = [...visits].sort((a, b) => b.date.localeCompare(a.date) || b.logged.localeCompare(a.logged));
  list.innerHTML = sorted.length ? "" : `<div class="card empty">No visits yet. Hit Randomise and go!</div>`;
  for (const x of sorted.slice(0, 60)) {
    const el = document.createElement("div");
    el.className = "card visit";
    el.innerHTML = `<div><div class="v-title">${esc(x.venue_name)}</div><div class="v-sub">${fmtDate(x.date)}${x.title ? " · " + esc(x.title) : ""}</div></div><button type="button" aria-label="Remove visit">✕</button>`;
    el.querySelector("button").addEventListener("click", () => {
      visits = visits.filter((y) => y.id !== x.id); saveVisits(); renderStreak(); renderWeekPill();
      toast(`Removed ${x.venue_name}`, "Undo", () => { visits.push(x); saveVisits(); renderStreak(); renderWeekPill(); });
    });
    list.appendChild(el);
  }
  $("#dataInfo").textContent = GENERATED ? `Event data refreshed ${new Date(GENERATED).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })} · ${VENUES.length} places · ${EVENTS.length} exhibitions/events` : "";
}
$("#calPrev").addEventListener("click", () => { calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() - 1, 1); renderStreak(); });
$("#calNext").addEventListener("click", () => { calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 1); renderStreak(); });

function fillLogForm() {
  const sel = $("#logVenue");
  sel.innerHTML = [...VENUES].sort((a, b) => a.name.localeCompare(b.name)).map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
  $("#logDate").value = isoDate(new Date());
}
$("#logBtn").addEventListener("click", () => {
  const id = $("#logVenue").value, date = $("#logDate").value;
  if (!id || !date) return;
  logVisit(id, $("#logTitle").value.trim(), date);
  $("#logTitle").value = "";
});
$("#exportBtn").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(visits, null, 1)], { type: "application/json" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `kunst-roulette-visits-${isoDate(new Date())}.json` });
  a.click(); URL.revokeObjectURL(a.href);
});
$("#importFile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  try {
    const arr = JSON.parse(await f.text());
    if (!Array.isArray(arr)) throw new Error("not a list");
    const ids = new Set(visits.map((x) => x.id));
    let n = 0;
    for (const x of arr) if (x && x.date && x.venue_id && !ids.has(x.id)) { visits.push(x); n++; }
    saveVisits(); renderStreak(); renderWeekPill(); toast(`Imported ${n} visit${n === 1 ? "" : "s"}`);
  } catch { toast("That file doesn't look like a visits export"); }
  e.target.value = "";
});

/* ================================================================ EXPLORE */
const ex = { when: "today", types: new Set(), kinds: new Set(), q: "" };
const WHEN_OPTS = { now: "Open now", today: "Today", tomorrow: "Tomorrow", weekend: "This weekend", week: "Next 7 days", month: "Next 30 days" };
function whenRange() {
  const now = new Date(), t = isoDate(now);
  switch (ex.when) {
    case "now": case "today": return [t, t];
    case "tomorrow": { const d = isoDate(addDays(now, 1)); return [d, d]; }
    case "weekend": {
      const dow = now.getDay(); // Fri-Sun
      const fri = dow === 0 ? addDays(now, -2) : dow === 6 ? addDays(now, -1) : addDays(now, 5 - dow);
      const start = fri < now ? now : fri;
      return [isoDate(start), isoDate(addDays(fri, 2))];
    }
    case "week": return [t, isoDate(addDays(now, 6))];
    default: return [t, isoDate(addDays(now, 29))];
  }
}
function exFilter() {
  const [a, b] = whenRange();
  const now = new Date();
  const q = ex.q.toLowerCase();
  const hideExpo = $("#exHideExpo").checked, free = $("#exFree").checked;
  return EVENTS.filter((e) => {
    if (e.end < a || e.start > b) return false;
    if (hideExpo && !e.one_off) return false;
    if (ex.types.size && !ex.types.has(e.type)) return false;
    const v = byId.get(e.venue_id);
    if (ex.kinds.size && !(v?.kinds || []).some((k) => ex.kinds.has(k))) return false;
    if (free && !/free|gratis|^0[,.]?0*$/i.test(e.price || "")) return false;
    if (q && !`${e.title} ${e.venue_name} ${e.description || ""}`.toLowerCase().includes(q)) return false;
    if (ex.when === "now") {
      if (!v) return false;
      if (e.one_off && e.time) {
        const r = parseRanges(e.time)[0]; const t = now.getHours() * 60 + now.getMinutes();
        if (r && !(r[0] - 60 <= t && t < r[1])) return false; // starting within the hour or running
      } else if (openUntil(v, now) === null) return false;
    }
    return true;
  });
}
function renderExploreFilters() {
  const w = $("#exWhen"); w.innerHTML = "";
  for (const [k, l] of Object.entries(WHEN_OPTS)) w.appendChild(chip(l, ex.when === k, () => { ex.when = k; renderExploreFilters(); renderExplore(); }));
  const t = $("#exTypes"); t.innerHTML = "";
  for (const [k, l] of Object.entries(TYPE_LABEL)) t.appendChild(chip(l, ex.types.has(k), () => { ex.types.has(k) ? ex.types.delete(k) : ex.types.add(k); renderExploreFilters(); renderExplore(); }));
  const kk = $("#exKinds"); kk.innerHTML = "";
  for (const [k, l] of Object.entries(KIND_LABEL)) kk.appendChild(chip(l, ex.kinds.has(k), () => { ex.kinds.has(k) ? ex.kinds.delete(k) : ex.kinds.add(k); renderExploreFilters(); renderExplore(); }));
  renderWebLinks();
}
function renderExplore() {
  const items = exFilter();
  const oneOffFirst = $("#exOneOff").checked;
  const today = isoDate(new Date());
  items.sort((x, y) =>
    (oneOffFirst ? y.one_off - x.one_off : 0) ||
    (x.one_off ? x.start.localeCompare(y.start) || (x.time || "").localeCompare(y.time || "") : x.end.localeCompare(y.end)) ||
    x.title.localeCompare(y.title));
  const one = items.filter((e) => e.one_off).length;
  $("#exCount").textContent = `${items.length} result${items.length === 1 ? "" : "s"} · ${one} one-off`;
  const list = $("#exList"); list.innerHTML = "";
  if (!items.length) { list.innerHTML = `<div class="card empty">Nothing found with these filters.<br>Try a wider time range, or use a web search below.</div>`; return; }
  for (const e of items.slice(0, 150)) {
    const v = byId.get(e.venue_id);
    const happening = e.start <= today && e.end >= today;
    const el = document.createElement("article");
    el.className = "card ev";
    el.innerHTML = `
      <div class="top-line">
        <span class="badge ${e.one_off ? "one" : ""}">${esc(TYPE_LABEL[e.type] || e.type)}</span>
        ${e.one_off && happening ? `<span class="badge now">Today</span>` : ""}
        <span>${e.one_off ? fmtDate(e.start) + (e.time ? " · " + esc(e.time) : "") : fmtRange(e.start, e.end)}</span>
        ${e.price ? `<span>· ${esc(e.price)}</span>` : ""}
      </div>
      <h4>${esc(e.title)}</h4>
      <div class="venue">${esc(e.venue_name || "")}${v?.address ? ` · <span class="hint">${esc(v.address)}</span>` : ""}</div>
      ${e.description ? `<div class="hint">${esc(e.description.slice(0, 180))}${e.description.length > 180 ? "…" : ""}</div>` : ""}
      <div class="ev-actions">
        ${e.url ? `<a class="btn small" href="${esc(e.url)}" target="_blank" rel="noopener">Info</a>` : ""}
        ${v ? `<a class="btn small" href="${mapsLink(v)}" target="_blank" rel="noopener">Directions</a>` : ""}
        ${v && happening ? `<button class="btn small ok" type="button">✓ I went</button>` : ""}
      </div>`;
    el.querySelector(".ok")?.addEventListener("click", () => logVisit(v.id, e.title, today));
    list.appendChild(el);
  }
}
function renderWebLinks() {
  const whenWord = { now: "vandaag", today: "vandaag", tomorrow: "morgen", weekend: "dit weekend", week: "deze week", month: "deze maand" }[ex.when];
  const typesNL = { opening: "opening expositie", lecture: "lezing kunst", performance: "performance", screening: "filmvertoning kunst", music: "concert experimenteel", workshop: "workshop kunst", tour: "rondleiding", event: "kunst evenement", exhibition: "tentoonstelling" };
  const picks = ex.types.size ? [...ex.types] : ["opening", "lecture", "performance"];
  const box = $("#webLinks"); box.innerHTML = "";
  for (const t of picks) {
    const q = `${typesNL[t]} Den Haag ${whenWord}`;
    const a = document.createElement("a");
    a.className = "chip link"; a.target = "_blank"; a.rel = "noopener";
    a.href = `https://www.google.com/search?q=${encodeURIComponent(q)}`;
    a.textContent = `🔎 ${q}`;
    box.appendChild(a);
  }
  const more = [
    ["Hoogtij programme", "https://www.hoogtij.net/programma/"],
    ["denhaag.com agenda", "https://denhaag.com/en/calendar"],
    ["Stroom agenda", "https://www.stroom.nl/agenda"],
  ];
  for (const [l, u] of more) {
    const a = Object.assign(document.createElement("a"), { className: "chip link", href: u, target: "_blank", rel: "noopener", textContent: "↗ " + l });
    box.appendChild(a);
  }
}
$("#exSearch").addEventListener("input", (e) => { ex.q = e.target.value; renderExplore(); });
["#exOneOff", "#exHideExpo", "#exFree"].forEach((s) => $(s).addEventListener("change", renderExplore));

/* ================================================================ boot */
(async function boot() {
  setNow();
  renderRandOptions();
  renderWeekPill();
  try {
    await loadData();
  } catch (err) {
    $("#randHint").textContent = "Couldn't load venue data. Check your connection and reload.";
    console.error(err);
    return;
  }
  updateRandHint();
  fillLogForm();
  renderExploreFilters();
  renderWeekPill();
  if ("serviceWorker" in navigator && location.protocol.startsWith("http") && !/localhost|127\.0\.0\.1/.test(location.hostname)) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
})();
