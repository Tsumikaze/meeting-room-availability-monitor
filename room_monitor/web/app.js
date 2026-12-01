"use strict";

const POLL_MS = 10000;
const IDLE_MS = 45000;               // close dialogs / calendar after this long without touches
const PRESETS = [15, 30, 45, 60, 90, 120];

const $ = (id) => document.getElementById(id);
const timeFmt = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit" });
const dateFmt = new Intl.DateTimeFormat("de-DE", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

let state = null;        // last /api/status
let lastOk = 0;
let busy = false;        // a booking request is running
let calOffset = 0;

/* ---------------- helpers ---------------- */
function setText(id, text) { const el = $(id); el.textContent = text || ""; return el; }

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function durText(min) {           // 90 -> "1,5 Std.", 75 -> "1 Std. 15 Min."
  const h = Math.floor(min / 60), m = min % 60;
  if (!h) return `${m} Min.`;
  if (!m) return `${h} Std.`;
  if (m === 30) return `${h},5 Std.`;
  return `${h} Std. ${m} Min.`;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = isError ? "toast error" : "toast";
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError ? 6000 : 4000);
}

async function post(path, body = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Room-Monitor": "1" },
    body: JSON.stringify(body),
  });
  let data = {};
  try { data = await res.json(); } catch (_) { /* ignore */ }
  if (!res.ok || !data.ok) throw new Error(data.message || "Aktion fehlgeschlagen.");
  return data;
}

/* ---------------- clock ---------------- */
function tickClock() {
  const now = new Date();
  $("time").textContent = timeFmt.format(now);
  $("date").textContent = dateFmt.format(now);
}

/* ---------------- main screen ---------------- */
function render(s) {
  state = s;
  document.body.className = s.status || "unknown";
  setText("room", s.room_name);
  setText("status", s.status_label);
  setText("headline", s.headline);

  const cur = s.current;
  // The pill carries "Gebucht"; when free the big headline already says "Verfügbar".
  document.querySelector(".pill").hidden = s.status === "free";

  const sub = $("subline");
  sub.textContent = s.subline || "";
  if (s.status === "free" && s.free_for) sub.textContent = `${s.subline} · noch ${s.free_for}`;
  // "Belegt bis" only adds information when a follow-up meeting extends the busy time.
  sub.hidden = Boolean(cur && !cur.busy_longer);

  $("details").hidden = !cur;
  if (cur) {
    setText("time-range", cur.time_range);
    setText("remaining", cur.remaining ? `· ${cur.remaining}` : "");
    $("organizer-row").hidden = !cur.organizer;
    setText("organizer", cur.organizer);
    $("attendees-row").hidden = !cur.attendee_count;
    setText("attendees", cur.attendee_count === 1 ? "1 Teilnehmer" : `${cur.attendee_count} Teilnehmer`);
    $("progress-bar").style.width = `${Math.min(100, Math.max(0, (cur.progress || 0) * 100))}%`;
  }

  // Buttons
  $("btn-book").hidden = !s.can_book;
  $("btn-end").hidden = !(cur && cur.booked_here && s.booking_enabled);
  $("btn-extend").hidden = !(cur && cur.booked_here && cur.can_extend && s.booking_enabled);

  renderAgenda(s);

  // Connection state
  const problem = s.error && (s.stale || !s.updated_at);
  $("conn").hidden = !problem;
  if (problem) setText("conn-text", s.updated_at ? `Kalender nicht erreichbar – Stand ${s.updated_at} Uhr` : "Kalender nicht erreichbar");
  setText("updated", s.updated_at && !problem ? `Aktualisiert ${s.updated_at} Uhr` : "");

  if (!$("book-overlay").hidden) renderDurations();
}

function renderAgenda(s) {
  const list = $("agenda");
  list.replaceChildren();
  for (const ev of s.today || []) {
    const li = el("li", s.current && ev.start === s.current.start && ev.subject === s.current.subject ? "now" : "");
    const box = el("div");
    box.append(el("div", "t", ev.time_range), el("div", "s", ev.subject));
    if (ev.organizer) box.append(el("div", "o", ev.organizer));
    li.append(box);
    list.append(li);
  }
  if (!list.children.length) list.append(el("li", "empty", "Keine weiteren Termine heute"));
  // Drop items that don't fit instead of cutting them in half.
  requestAnimationFrame(() => {
    while (list.children.length > 1 && list.scrollHeight > list.clientHeight + 1) list.lastElementChild.remove();
  });
}

async function poll() {
  try {
    const res = await fetch("/api/status", { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    render(await res.json());
    lastOk = Date.now();
  } catch (e) {
    if (Date.now() - lastOk > 5 * 60 * 1000) {
      document.body.className = "unknown";
      setText("status", "Keine Daten");
      setText("headline", "Keine Daten");
      setText("subline", "Anzeige-Dienst nicht erreichbar");
      $("btn-book").hidden = $("btn-end").hidden = $("btn-extend").hidden = true;
    }
  }
}

/* ---------------- overlays ---------------- */
function closeAll() {
  for (const id of ["book-overlay", "confirm-overlay", "calendar"]) $(id).hidden = true;
}
document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeAll));
for (const id of ["book-overlay", "confirm-overlay"]) {
  $(id).addEventListener("click", (e) => { if (e.target.id === id) closeAll(); });  // tap outside
}

/* ---------------- booking ---------------- */
let selected = null;

function bookingOptions() {
  const max = state.max_minutes || 240;
  const free = state.free_minutes;                       // null = free for the rest of the lookahead
  const opts = PRESETS.filter((m) => m <= max).map((m) => ({ minutes: m, label: durText(m) }));
  const nextToday = state.next && state.next.day_label === "Heute";
  if (nextToday && free !== null && free >= 5 && free <= max && !PRESETS.includes(free)) {
    opts.push({ minutes: free, label: `Bis ${timeFmt.format(new Date(state.next.start))}`, untilNext: true });
    opts.sort((a, b) => a.minutes - b.minutes);
  }
  return opts.map((o) => ({ ...o, ok: free === null || o.minutes <= free }));
}

function renderDurations() {
  const box = $("durations");
  box.replaceChildren();
  const opts = bookingOptions();
  if (selected && !opts.some((o) => o.minutes === selected && o.ok)) selected = null;
  for (const o of opts) {
    const b = el("button", "dur" + (o.minutes === selected ? " sel" : ""));
    b.disabled = !o.ok;
    const end = new Date(Date.now() + o.minutes * 60000);
    b.append(el("b", null, o.label), el("span", null, o.untilNext ? durText(o.minutes) : `bis ${timeFmt.format(end)} Uhr`));
    b.addEventListener("click", () => { selected = o.minutes; renderDurations(); });
    box.append(b);
  }
  const nxt = state.next;
  setText("book-sub", `${state.room_name} · ab jetzt (${timeFmt.format(new Date())} Uhr)`);
  setText("book-hint", nxt && nxt.day_label === "Heute"
    ? `Nächster Termin: ${nxt.subject}, ${nxt.time_range}`
    : "Heute keine weiteren Termine");
  if (!opts.some((o) => o.ok)) setText("book-hint", "Der nächste Termin beginnt gleich – Buchen ist nicht mehr möglich.");
  const btn = $("book-confirm");
  btn.disabled = !selected || busy;
  btn.textContent = busy ? "Wird gebucht …" : selected ? `${durText(selected)} buchen` : "Jetzt buchen";
}

$("btn-book").addEventListener("click", () => {
  if (!state || !state.can_book) return;
  selected = null;
  closeAll();
  $("book-overlay").hidden = false;
  renderDurations();
});

$("book-confirm").addEventListener("click", async () => {
  if (!selected || busy) return;
  busy = true; renderDurations();
  try {
    const r = await post("/api/book", { minutes: selected });
    closeAll(); render(r.status); toast(r.message);
  } catch (e) {
    toast(e.message, true);
  } finally {
    busy = false; if (!$("book-overlay").hidden) renderDurations();
  }
});

$("btn-end").addEventListener("click", () => { closeAll(); $("confirm-overlay").hidden = false; });
$("confirm-yes").addEventListener("click", async () => {
  if (busy) return;
  busy = true;
  try {
    const r = await post("/api/end");
    closeAll(); render(r.status); toast(r.message);
  } catch (e) { closeAll(); toast(e.message, true); }
  finally { busy = false; }
});

$("btn-extend").addEventListener("click", async () => {
  if (busy) return;
  busy = true;
  try { const r = await post("/api/extend"); render(r.status); toast(r.message); }
  catch (e) { toast(e.message, true); }
  finally { busy = false; }
});

/* ---------------- calendar ---------------- */
const DAY_FROM = 7 * 60, DAY_TO = 20 * 60;   // default visible range, widened if needed

async function loadDay(offset) {
  calOffset = offset;
  let day;
  try {
    const res = await fetch(`/api/day?offset=${offset}`, { cache: "no-store" });
    day = await res.json();
  } catch (e) { toast("Kalender konnte nicht geladen werden.", true); return; }
  calOffset = day.offset;
  setText("cal-label", day.label);
  $("cal-prev").disabled = day.offset <= 0;
  $("cal-next").disabled = day.offset >= day.max_offset;
  $("cal-today").disabled = day.offset === 0;

  const timed = day.events.filter((e) => !e.is_all_day);
  let from = DAY_FROM, to = DAY_TO;
  for (const e of timed) { from = Math.min(from, e.start_min); to = Math.max(to, e.end_min); }
  if (day.now_min !== null) { from = Math.min(from, day.now_min); to = Math.max(to, day.now_min + 30); }
  from = Math.floor(from / 60) * 60; to = Math.min(24 * 60, Math.ceil(to / 60) * 60);

  const grid = $("cal-grid");
  grid.replaceChildren();
  const hourPx = parseFloat(getComputedStyle(grid).getPropertyValue("--hour")) * Math.min(innerWidth, innerHeight) / 100;
  const y = (min) => ((min - from) / 60) * hourPx;

  for (let m = from; m < to; m += 60) grid.append(el("div", "cal-hour", `${String(m / 60).padStart(2, "0")}:00`));

  const allDay = day.events.filter((e) => e.is_all_day);
  for (const e of [...allDay, ...timed]) {
    const top = e.is_all_day ? 0 : y(e.start_min);
    const h = e.is_all_day ? hourPx * 0.6 : Math.max(y(e.end_min) - top - 3, hourPx * 0.32);
    const box = el("div", "cal-ev" + (e.is_now ? " now" : "") + (e.booked_here ? " here" : "") + (h < hourPx * 0.7 ? " short" : ""));
    box.style.top = `${top + 1}px`;
    box.style.height = `${h}px`;
    box.append(el("div", "s", e.subject));
    box.append(el("div", "t", e.organizer ? `${e.time_range} · ${e.organizer}` : e.time_range));
    grid.append(box);
  }
  if (!day.events.length) grid.append(el("div", "cal-empty", "Keine Termine an diesem Tag"));

  if (day.now_min !== null) {
    const line = el("div", "cal-now");
    line.style.top = `${y(day.now_min)}px`;
    grid.append(line);
  }
  // Scroll so "now" (or the first meeting, or 08:00) is near the top.
  const focus = day.now_min ?? (timed[0] ? timed[0].start_min : 8 * 60);
  $("cal-body").scrollTop = Math.max(0, y(focus) - hourPx);
}

$("btn-cal").addEventListener("click", () => { closeAll(); $("calendar").hidden = false; loadDay(0); });
$("cal-prev").addEventListener("click", () => loadDay(calOffset - 1));
$("cal-next").addEventListener("click", () => loadDay(calOffset + 1));
$("cal-today").addEventListener("click", () => loadDay(0));

// Swipe left/right in the calendar to change the day.
let touchX = null;
$("cal-body").addEventListener("touchstart", (e) => { touchX = e.touches[0].clientX; }, { passive: true });
$("cal-body").addEventListener("touchend", (e) => {
  if (touchX === null) return;
  const dx = e.changedTouches[0].clientX - touchX;
  touchX = null;
  if (Math.abs(dx) > innerWidth * 0.15) {
    if (dx < 0 && !$("cal-next").disabled) loadDay(calOffset + 1);
    if (dx > 0 && !$("cal-prev").disabled) loadDay(calOffset - 1);
  }
});

/* ---------------- idle reset ---------------- */
let lastTouch = Date.now();
for (const ev of ["pointerdown", "touchstart", "keydown"]) addEventListener(ev, () => (lastTouch = Date.now()), { passive: true });
setInterval(() => {
  if (Date.now() - lastTouch > IDLE_MS && !busy) closeAll();
}, 2000);
addEventListener("contextmenu", (e) => e.preventDefault());   // long-press menu

/* ---------------- start ---------------- */
tickClock();
setInterval(tickClock, 1000);
poll();
setInterval(poll, POLL_MS);

// Reload once a night to pick up updates and avoid memory creep.
setInterval(() => {
  const now = new Date();
  if (now.getHours() === 3 && now.getMinutes() === 0 && Date.now() - lastTouch > IDLE_MS) location.reload();
}, 60000);
