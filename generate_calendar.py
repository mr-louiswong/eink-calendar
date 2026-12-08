import os
import html
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

import requests
import icalendar
import recurring_ical_events
from playwright.sync_api import sync_playwright

# --- CONFIGURATION ---
TIMEZONE = ZoneInfo("Asia/Hong_Kong")

# Landscape (1600x1200) or Portrait (1200x1600) for reTerminal E1004
WIDTH = 1600
HEIGHT = 1200
OUTPUT_FILE = "calendar.png"

# Spectra 6 high-contrast palette (Blue, Red, Green, Yellow)
# Rename the "name" fields to match your family members or categories
CALENDARS = [
    {
        "name": "Estrina",
        "color": "#004CFF",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_1_URL", ""),
    },
    {
        "name": "Lorenz",
        "color": "#E53935",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_2_URL", ""),
    },
    {
        "name": "Emily",
        "color": "#1DB954",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_3_URL", ""),
    },
    {
        "name": "Louis",
        "color": "#FFD800",
        "text_color": "#000000",
        "url": os.getenv("CAL_4_URL", ""),
    },
]


def get_week_bounds(now: datetime):
    """Returns Monday 00:00 and next Monday 00:00 for the current week."""
    monday = (now - timedelta(days=now.weekday())).date()
    start_dt = datetime.combine(monday, time.min, tzinfo=TIMEZONE)
    end_dt = start_dt + timedelta(days=7)
    return monday, start_dt, end_dt


def fetch_week_events(monday: date, start_dt: datetime, end_dt: datetime):
    days = {monday + timedelta(days=i): [] for i in range(7)}

    for cal_cfg in CALENDARS:
        url = cal_cfg["url"].strip()
        if not url:
            print(f"Skipping {cal_cfg['name']}: no URL provided.")
            continue

        try:
            resp = requests.get(url, timeout=20)
            resp.raise_for_status()
            cal = icalendar.Calendar.from_ical(resp.content)
            events = recurring_ical_events.of(cal).between(start_dt, end_dt)
        except Exception as exc:
            print(f"Warning: failed to load {cal_cfg['name']}: {exc}")
            continue

        for ev in events:
            summary = str(ev.get("SUMMARY", "(No title)")).strip()
            dtstart = ev.get("DTSTART").dt
            dtend = ev.get("DTEND").dt if ev.get("DTEND") else dtstart

            # Handle all-day events (date) vs timed events (datetime)
            if isinstance(dtstart, date) and not isinstance(dtstart, datetime):
                ev_start_date = dtstart
                # iCal all-day DTEND is exclusive
                ev_end_date = dtend - timedelta(days=1) if isinstance(dtend, date) else dtstart
                cur = max(ev_start_date, monday)
                last = min(ev_end_date, monday + timedelta(days=6))
                while cur <= last:
                    days[cur].append(
                        {
                            "title": summary,
                            "all_day": True,
                            "time_str": "ALL DAY",
                            "sort_key": (0, time.min),
                            "color": cal_cfg["color"],
                            "text_color": cal_cfg["text_color"],
                        }
                    )
                    cur += timedelta(days=1)
            else:
                if dtstart.tzinfo is None:
                    dtstart = dtstart.replace(tzinfo=TIMEZONE)
                else:
                    dtstart = dtstart.astimezone(TIMEZONE)

                ev_date = dtstart.date()
                if ev_date in days:
                    days[ev_date].append(
                        {
                            "title": summary,
                            "all_day": False,
                            "time_str": dtstart.strftime("%H:%M"),
                            "sort_key": (1, dtstart.time()),
                            "color": cal_cfg["color"],
                            "text_color": cal_cfg["text_color"],
                        }
                    )

    for d in days:
        days[d].sort(key=lambda e: e["sort_key"])

    return days


def build_html(now: datetime, monday: date, days_events: dict) -> str:
    today = now.date()
    sunday = monday + timedelta(days=6)
    week_range = f"{monday.strftime('%b %d')} – {sunday.strftime('%b %d, %Y')}"
    updated_str = now.strftime("Updated %a %H:%M")

    legend_html = "".join(
        f"""
        <div class="legend-item">
          <span class="legend-dot" style="background:{c['color']};"></span>
          <span>{html.escape(c['name'])}</span>
        </div>
        """
        for c in CALENDARS
    )

    columns_html = []
    for i in range(7):
        d = monday + timedelta(days=i)
        is_today = d == today
        is_weekend = i >= 5
        col_cls = "day-col today" if is_today else ("day-col weekend" if is_weekend else "day-col")

        cards = []
        for ev in days_events[d]:
            title = html.escape(ev["title"])
            if ev["all_day"]:
                cards.append(
                    f"""
                    <div class="event all-day" style="background:{ev['color']}; color:{ev['text_color']};">
                      <div class="event-title">{title}</div>
                    </div>
                    """
                )
            else:
                cards.append(
                    f"""
                    <div class="event timed" style="border-left: 8px solid {ev['color']};">
                      <div class="event-time">{ev['time_str']}</div>
                      <div class="event-title">{title}</div>
                    </div>
                    """
                )

        if not cards:
            cards.append('<div class="empty">—</div>')

        columns_html.append(
            f"""
            <div class="{col_cls}">
              <div class="day-header">
                <div class="day-name">{d.strftime('%a').upper()}</div>
                <div class="day-num">{d.strftime('%d')}</div>
              </div>
              <div class="events-list">
                {''.join(cards)}
              </div>
            </div>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: {WIDTH}px;
    height: {HEIGHT}px;
    background: #FFFFFF;
    color: #000000;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }}
  .header {{
    height: 110px;
    padding: 0 32px;
    border-bottom: 4px solid #000000;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }}
  .title-block h1 {{
    font-size: 44px;
    font-weight: 800;
    letter-spacing: -0.5px;
  }}
  .updated {{
    font-size: 20px;
    font-weight: 600;
    margin-top: 4px;
  }}
  .legend {{
    display: flex;
    gap: 24px;
    align-items: center;
  }}
  .legend-item {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 22px;
    font-weight: 700;
  }}
  .legend-dot {{
    width: 22px;
    height: 22px;
    border: 2px solid #000000;
    display: inline-block;
  }}
  .grid {{
    flex: 1;
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    height: calc({HEIGHT}px - 110px);
  }}
  .day-col {{
    border-right: 2px solid #000000;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }}
  .day-col:last-child {{ border-right: none; }}
  .day-header {{
    padding: 16px 10px;
    text-align: center;
    border-bottom: 3px solid #000000;
  }}
  .day-col.today .day-header {{
    background: #E53935;
    color: #FFFFFF;
  }}
  .day-col.weekend .day-header {{
    background: #FFD800;
    color: #000000;
  }}
  .day-name {{
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 1px;
  }}
  .day-num {{
    font-size: 40px;
    font-weight: 900;
    line-height: 1.1;
  }}
  .events-list {{
    padding: 12px 10px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    overflow: hidden;
  }}
  .event {{
    padding: 8px 10px;
    border: 2px solid #000000;
  }}
  .event.all-day {{
    font-weight: 800;
    font-size: 19px;
  }}
  .event.timed {{
    background: #FFFFFF;
  }}
  .event-time {{
    font-size: 18px;
    font-weight: 800;
    margin-bottom: 2px;
  }}
  .event-title {{
    font-size: 20px;
    font-weight: 700;
    line-height: 1.2;
    word-wrap: break-word;
  }}
  .empty {{
    text-align: center;
    font-size: 28px;
    font-weight: 700;
    margin-top: 24px;
  }}
</style>
</head>
<body>
  <div class="header">
    <div class="title-block">
      <h1>{week_range}</h1>
      <div class="updated">{updated_str}</div>
    </div>
    <div class="legend">{legend_html}</div>
  </div>
  <div class="grid">
    {''.join(columns_html)}
  </div>
</body>
</html>"""


def main():
    now = datetime.now(TIMEZONE)
    monday, start_dt, end_dt = get_week_bounds(now)
    days_events = fetch_week_events(monday, start_dt, end_dt)
    html_content = build_html(now, monday, days_events)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        page.set_content(html_content, wait_until="load")
        page.screenshot(path=OUTPUT_FILE, full_page=False)
        browser.close()

    print(f"Saved {OUTPUT_FILE} ({WIDTH}x{HEIGHT})")


if __name__ == "__main__":
    main()