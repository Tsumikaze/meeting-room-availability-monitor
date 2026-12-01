# Meeting Room Availability Monitor

Raspberry Pi touch display for a meeting room with two doors. Each door has a touch screen that
shows whether the room is free and lets people book it on the spot, using the room's
Outlook / Microsoft 365 calendar via the Microsoft Graph API. The layout follows the style of
room-booking panels: status on the left, today's agenda on the right, large touch buttons.

| Room free | Room booked |
|---|---|
| ![Verfügbar](docs/screen-verfuegbar.png) | ![Gebucht](docs/screen-gebucht.png) |
| **Verfügbar** in green: "Frei bis 10:52 · noch 50 Min.", buttons **Raum buchen** and **Kalender** | **GEBUCHT** in red: meeting title, time, remaining time, organizer, attendees, progress bar |

| Raum buchen | Kalender |
|---|---|
| ![Raum buchen](docs/screen-buchen.png) | ![Kalender](docs/screen-kalender.png) |
| Pick a duration (15 Min. – 2 Std., or "Bis 10:52" until the next meeting). Durations that would collide with the next meeting are greyed out. | Day view with a "now" line. ‹ › buttons or swipe to see the next days. |

All screen text is in German. The right side always shows a clock, the date and today's meetings.

**Touch functions**
* **Raum buchen**: books the room *from now* for the chosen duration. The meeting appears in the
  room's Outlook calendar as "Spontanbesprechung" (configurable).
* **Kalender**: full-screen day view of the room calendar for today and the next 6 days.
* **Beenden** / **+15 Min.**: only shown while a meeting that was **booked at the panel** is running.
  Ends it early (frees the room) or extends it, if the room is free afterwards. Meetings booked in
  Outlook can't be changed or cancelled at the panel.
* Dialogs and the calendar close automatically after 45 seconds without a touch.

Example: in Outlook you book the room for **"Board Meeting" on 3 December, 10:00–11:00**.
From 10:00 to 11:00 the screens turn red and show *GEBUCHT · Board Meeting · 10:00 – 11:00 · noch 25 Min.*;
otherwise they are green with *VERFÜGBAR*.

## How it works

```
Outlook ──> Room mailbox calendar ──> Microsoft Graph API
                                           │  (every 60 s, app-only auth)
                                           ▼
             Raspberry Pi: python3 -m room_monitor  (http://127.0.0.1:8080)
                                           │
                     Chromium kiosk ───────┴──── HDMI 1 ──> screen at door 1
                     (outputs mirrored)          HDMI 2 ──> screen at door 2
```

* `room_monitor/graph.py`: reads `/users/{room}/calendarView` (client-credentials flow)
* `room_monitor/status.py`: decides *Gebucht / Verfügbar* and builds the German texts
* `room_monitor/server.py`: small local web server and background poller. If Microsoft 365 is
  unreachable, it keeps showing the last known state and adds a warning. Every booking action
  re-reads the calendar first, so a meeting booked in Outlook a second earlier is never double-booked.
* `room_monitor/web/`: the full-screen page (scales to any resolution, landscape or portrait)
* `deploy/`: install script, systemd service, Chromium kiosk launcher

Only Python 3.11+ and `requests` are needed. Both come with Raspberry Pi OS Bookworm.

Notes on what counts as "booked":
* Cancelled meetings and meetings marked *Frei* are ignored.
* Back-to-back meetings are merged ("Belegt bis 12:30").
* Meetings marked *Privat* show as "Privater Termin", without the title or organizer.
* All-day bookings show as "Ganztägig".

---

## 1. Microsoft 365 setup (one time, needs an admin)

### 1a. Room mailbox
The room should be a **room mailbox** (Exchange admin center → Resources). People book it by
adding the room in Outlook ("Raum hinzufügen" / Room Finder) or inviting its e-mail address.

By default Exchange **replaces the meeting title with the organizer's name** in room calendars.
To show the real meeting title ("Board Meeting"), run this once in Exchange Online PowerShell:

```powershell
Connect-ExchangeOnline
Set-CalendarProcessing -Identity "besprechungsraum1@example.com" -DeleteSubject $false -AddOrganizerToSubject $false
```

This only applies to bookings made after the change.

### 1b. App registration
1. [Entra admin center](https://entra.microsoft.com) → *Identity → Applications → App registrations → New registration*.
   Name it e.g. "Raumanzeige", single tenant, no redirect URI.
2. *API permissions → Add a permission → Microsoft Graph → **Application permissions*** →
   `Calendars.ReadWrite` → **Grant admin consent**.
   (`Calendars.ReadWrite` is needed for the **Raum buchen** button. For a display-only setup
   without booking, set `[booking] enabled = false` in `config.toml` and use `Calendars.Read`.)
3. *Certificates & secrets → New client secret*. Copy the **value** (it is shown only once).
4. Note the **Application (client) ID** and **Directory (tenant) ID** from *Overview*.

### 1c. Limit the app to the room (recommended)
Without this, an application permission can read and change **every** mailbox's calendar in the
tenant. With booking enabled this step is strongly recommended.
Restrict it to the room mailbox:

```powershell
# Mail-enabled security group that contains only the room mailbox(es)
New-DistributionGroup -Name "Raumanzeige-Raeume" -Type Security -Members "besprechungsraum1@example.com"
New-ApplicationAccessPolicy -AppId <client-id> -PolicyScopeGroupId "Raumanzeige-Raeume" `
  -AccessRight RestrictAccess -Description "Raumanzeige: nur Raumkalender"
Test-ApplicationAccessPolicy -AppId <client-id> -Identity "besprechungsraum1@example.com"
```

(Microsoft is replacing Application Access Policies with *RBAC for Applications*. Either works.)

---

## 2. Raspberry Pi setup

Hardware: Raspberry Pi 4 or 5 (two micro-HDMI outputs), two screens, Raspberry Pi OS **with
desktop** (Bookworm or newer). Identical screens are easiest for mirroring.

```bash
git clone https://github.com/Tsumikaze/meeting-room-availability-monitor.git
cd meeting-room-availability-monitor
./deploy/install.sh
nano config.toml          # room name, mailbox, tenant_id, client_id, client_secret
python3 -m room_monitor --check   # test the connection; prints the current status as JSON
sudo systemctl restart room-monitor
sudo reboot
```

`install.sh` will:
* install Chromium and `wlr-randr`
* set the time zone (`Europe/Berlin`; override with `TIMEZONE=... ./deploy/install.sh`)
* create `config.toml` from `config.example.toml` (git-ignored, `chmod 600`)
* install and start the `room-monitor` systemd service
* add a desktop autostart entry that runs `deploy/kiosk.sh`
* enable desktop auto-login and turn off screen blanking

After a reboot, `kiosk.sh` mirrors both HDMI outputs and opens the page full screen in Chromium
(pinch-zoom and swipe-back disabled). To use your own display layout instead, change the
autostart entry to `MIRROR=0 .../kiosk.sh`.

**Touch screens:** connect each screen's touch USB cable to the Pi. With mirrored, identical
screens both touch panels work on the same page. If a touch lands in the wrong place (common
with two different screens), map each touch device to its output in
`~/.config/labwc/rc.xml`, e.g.
`<touch deviceName="<name from libinput list-devices>" mapToOutput="HDMI-A-2"/>`.

Meetings booked at the panel are created directly in the room mailbox's calendar with the
Outlook category **"Raumanzeige"**. The organizer is shown as "Am Raum gebucht". Only these
meetings can be ended or extended at the panel. Booking settings live in the `[booking]`
section of `config.toml` (on/off, meeting title, maximum duration).

### Testing without Microsoft 365
```bash
python3 -m room_monitor --demo     # then open http://127.0.0.1:8080
```
Demo mode shows a fake "Board Meeting" during the first half of every hour. Booking, ending and
extending work in demo mode too (kept in memory only).

### Useful commands
```bash
journalctl -u room-monitor -f          # logs
sudo systemctl restart room-monitor    # after editing config.toml
curl -s localhost:8080/api/status      # current status as JSON
```

### Troubleshooting
| Symptom | Cause |
|---|---|
| Grey screen "Keine Daten" | Service can't reach Graph yet: check `python3 -m room_monitor --check` |
| `401`/`403` from Graph | Admin consent missing, wrong secret, or the access policy doesn't include the room |
| "Kalender nicht erreichbar" when booking | App only has `Calendars.Read`: add `Calendars.ReadWrite` + admin consent, or disable booking |
| Title shows the organizer's name | Run `Set-CalendarProcessing` (1a). Only new bookings are affected |
| Times are off by 1–2 hours | Wrong time zone on the Pi (`timedatectl`) or in `config.toml` |
| Only one screen shows the page | Check `wlr-randr` output; set both screens to the same resolution |
| Client secret expired | Secrets expire (max. 24 months): create a new one and update `config.toml` |

## Development

```bash
pip install -r requirements-dev.txt requests
python3 -m pytest
```
