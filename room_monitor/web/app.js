"use strict";

const POLL_MS = 10000;
const $ = (id) => document.getElementById(id);

const timeFmt = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit" });
const dateFmt = new Intl.DateTimeFormat("de-DE", {
  weekday: "long", day: "numeric", month: "long", year: "numeric",
});

let lastOk = 0;

function tickClock() {
  const now = new Date();
  $("time").textContent = timeFmt.format(now);
  $("date").textContent = dateFmt.format(now);
}

function setText(id, text) {
  const el = $(id);
  el.textContent = text || "";
  return el;
}

function render(s) {
  document.body.className = s.status || "unknown";
  setText("room", s.room_name);
  setText("status", s.status_label);
  setText("headline", s.headline);
  setText("subline", s.subline);

  // Current meeting details
  const cur = s.current;
  $("details").hidden = !cur;
  if (cur) {
    setText("time-range", cur.time_range);
    setText("remaining", cur.remaining ? `· ${cur.remaining}` : "");
    $("organizer-row").hidden = !cur.organizer;
    setText("organizer", cur.organizer ? `Gebucht von ${cur.organizer}` : "");
    $("attendees-row").hidden = !cur.attendee_count;
    setText("attendees", cur.attendee_count === 1 ? "1 Teilnehmer" : `${cur.attendee_count} Teilnehmer`);
    $("progress-bar").style.width = `${Math.min(100, Math.max(0, (cur.progress || 0) * 100))}%`;
  }

  // Next meeting + rest of today
  const nxt = s.next;
  $("agenda").hidden = !nxt;
  if (nxt) {
    setText("next-title", nxt.subject);
    const when = nxt.day_label === "Heute"
      ? `${nxt.time_range} · ${nxt.starts_in}`
      : `${nxt.day_label}, ${nxt.time_range}`;
    setText("next-meta", nxt.organizer ? `${when} · ${nxt.organizer}` : when);

    const list = $("later");
    list.replaceChildren();
    for (const ev of s.later_today || []) {
      const li = document.createElement("li");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = ev.time_range;
      const sub = document.createElement("span");
      sub.className = "s";
      sub.textContent = ev.subject;
      li.append(t, sub);
      list.append(li);
    }
    if (!list.children.length) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = nxt.day_label === "Heute" ? "Danach heute keine weiteren Termine" : "";
      list.append(li);
    }
  }

  // Footer: connection state
  const footer = $("footer");
  if (s.error && (s.stale || !s.updated_at)) {
    footer.className = "footer warn";
    footer.textContent = s.updated_at
      ? `⚠ Kalender nicht erreichbar – Stand ${s.updated_at} Uhr`
      : "⚠ Kalender nicht erreichbar";
  } else {
    footer.className = "footer";
    footer.textContent = s.updated_at ? `Aktualisiert ${s.updated_at} Uhr` : "";
  }
}

async function poll() {
  try {
    const res = await fetch("/api/status", { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    render(await res.json());
    lastOk = Date.now();
  } catch (e) {
    // Local server unreachable (e.g. restarting): keep showing the last state.
    if (Date.now() - lastOk > 5 * 60 * 1000) {
      document.body.className = "unknown";
      setText("status", "Keine Daten");
      setText("footer", "⚠ Anzeige-Dienst nicht erreichbar").className = "footer warn";
    }
  }
}

tickClock();
setInterval(tickClock, 1000);
poll();
setInterval(poll, POLL_MS);

// Reload the whole page once a night to pick up updates and avoid memory creep.
setInterval(() => {
  const now = new Date();
  if (now.getHours() === 3 && now.getMinutes() === 0) location.reload();
}, 60000);
