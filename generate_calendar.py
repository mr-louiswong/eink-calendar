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

# Landscape (1600x1200) for reTerminal E1004
WIDTH = 1600
HEIGHT = 1200
OUTPUT_FILE = "calendar.png"

# Timeline bounds (24-hour format)
START_HOUR = 8   # 08:00
END_HOUR = 19    # 19:00
TOTAL_MINUTES = (END_HOUR - START_HOUR) * 60

# Spectra 6 high-contrast palette (Red, Blue, Green, Yellow)
CALENDARS = [
    {
        "name": "👧",
        "color": "#E53935",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_1_URL", ""),
    },
    {
        "name": "👶",
        "color": "#004CFF",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_2_URL", ""),
    },
    {
        "name": "E",
        "color": "#1DB954",
        "text_color": "#FFFFFF",
        "url": os.getenv("CAL_3_URL", ""),
    },
    {
        "name": "L",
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


def to_local_dt(dt_val: datetime) -> datetime:
    if dt_val.tzinfo is None:
        return dt_val.replace(tzinfo=TIMEZONE)
    return dt_val.astimezone(TIMEZONE)


def fetch_week_events(monday: date, start_dt: datetime, end_dt: datetime):
    all_day_by_day = {monday + timedelta(days=i): [] for i in range(7)}
    timed_by_day = {monday + timedelta(days=i): [] for i in range(7)}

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
            dtend = ev.get("DTEND").dt if ev.get("DTEND") else None

            # All-day events (date without time)
            if isinstance(dtstart, date) and not isinstance(dtstart, datetime):
                ev_start_date = dtstart
                ev_end_date = dtend - timedelta(days=1) if isinstance(dtend, date) else dtstart
                cur = max(ev_start_date, monday)
                last = min(ev_end_date, monday + timedelta(days=6))
                while cur <= last:
                    all_day_by_day[cur].append(
                        {
                            "title": summary,
                            "color": cal_cfg["color"],
                            "text_color": cal_cfg["text_color"],
                        }
                    )
                    cur += timedelta(days=1)
            else:
                local_start = to_local_dt(dtstart)
                if isinstance(dtend, datetime):
                    local_end = to_local_dt(dtend)
                else:
                    local_end = local_start + timedelta(hours=1)

                if local_end <= local_start:
                    local_end = local_start + timedelta(hours=1)

                ev_date = local_start.date()
                if ev_date in timed_by_day:
                    start_mins = local_start.hour * 60 + local_start.minute
                    # If event crosses midnight, cap visual end at END_HOUR
                    if local_end.date() > ev_date:
                        end_mins = END_HOUR * 60
                    else:
                        end_mins = local_end.hour * 60 + local_end.minute

                    timed_by_day[ev_date].append(
                        {
                            "title": summary,
                            "time_str": f"{local_start.strftime('%H:%M')}–{local_end.strftime('%H:%M')}",
                            "start_mins": start_mins,
                            "end_mins": max(end_mins, start_mins + 30),
                            "color": cal_cfg["color"],
                            "text_color": cal_cfg["text_color"],
                        }
                    )

    for d in timed_by_day:
        timed_by_day[d].sort(key=lambda e: (e["start_mins"], e["end_mins"]))

    return all_day_by_day, timed_by_day


def layout_day_events(events: list) -> list:
    """Assigns vertical % position and side-by-side columns for overlapping events."""
    scale_start = START_HOUR * 60
    scale_end = END_HOUR * 60

    positioned = []
    for ev in events:
        # Clamp start so early/late events stay visible on the 08:00-19:00 grid
        vis_start = max(scale_start, min(ev["start_mins"], scale_end - 45))
        duration = max(45, ev["end_mins"] - ev["start_mins"])
        vis_end = min(scale_end, vis_start + duration)

        top_pct = (vis_start - scale_start) / TOTAL_MINUTES * 100
        height_pct = (vis_end - vis_start) / TOTAL_MINUTES * 100

        positioned.append(
            {
                **ev,
                "vis_start": vis_start,
                "vis_end": vis_end,
                "top_pct": top_pct,
                "height_pct": height_pct,
                "col": 0,
                "total_cols": 1,
            }
        )

    # Simple overlap grouping so concurrent events sit side-by-side
    clusters = []
    for ev in positioned:
        placed = False
        for cluster in clusters:
            if any(ev["vis_start"] < other["vis_end"] and ev["vis_end"] > other["vis_start"] for other in cluster):
                cluster.append(ev)
                placed = True
                break
        if not placed:
            clusters.append([ev])

    for cluster in clusters:
        cols_end = []
        for ev in cluster:
            assigned = False
            for idx, end_t in enumerate(cols_end):
                if ev["vis_start"] >= end_t:
                    ev["col"] = idx
                    cols_end[idx] = ev["vis_end"]
                    assigned = True
                    break
            if not assigned:
                ev["col"] = len(cols_end)
                cols_end.append(ev["vis_end"])
        total = len(cols_end)
        for ev in cluster:
            ev["total_cols"] = total

    return positioned


def build_html(now: datetime, monday: date, all_day_by_day: dict, timed_by_day: dict) -> str:
    sunday = monday + timedelta(days=6)
    week_range = f"{monday.strftime('%b %d')} – {sunday.strftime('%b %d, %Y')}"
    updated_str = now.strftime("Updated %a %H:%M")

    has_any_all_day = any(len(v) > 0 for v in all_day_by_day.values())

    legend_html = "".join(
        f"""
        <div class="legend-item">
          <span class="legend-dot" style="background:{c['color']};"></span>
          <span>{html.escape(c['name'])}</span>
        </div>
        """
        for c in CALENDARS
    )

    # Time axis labels (08:00 to 19:00)
    time_labels_html = []
    hour_lines_html = []
    for h in range(START_HOUR, END_HOUR + 1):
        pct = ((h - START_HOUR) * 60 / TOTAL_MINUTES) * 100
        if h < END_HOUR:
            time_labels_html.append(
                f'<div class="time-label" style="top:{pct:.2f}%;">{h:02d}:00</div>'
            )
            hour_lines_html.append(
                f'<div class="hour-line" style="top:{pct:.2f}%;"></div>'
            )

    day_headers_html = []
    all_day_cells_html = []
    day_timelines_html = []

    for i in range(7):
        d = monday + timedelta(days=i)

        day_headers_html.append(
            f"""
            <div class="day-header">
              <div class="day-name">{d.strftime('%a').upper()}</div>
              <div class="day-num">{d.strftime('%d')}</div>
            </div>
            """
        )

        if has_any_all_day:
            ad_cards = "".join(
                f"""
                <div class="event all-day" style="background:{ev['color']}; color:{ev['text_color']};">
                  {html.escape(ev['title'])}
                </div>
                """
                for ev in all_day_by_day[d]
            )
            all_day_cells_html.append(f'<div class="all-day-cell">{ad_cards}</div>')

        laid_out = layout_day_events(timed_by_day[d])
        cards_html = []
        for ev in laid_out:
            width_pct = 100 / ev["total_cols"]
            left_pct = ev["col"] * width_pct
            title = html.escape(ev["title"])
            cards_html.append(
                f"""
                <div class="event timed" style="
                  top: {ev['top_pct']:.2f}%;
                  height: {ev['height_pct']:.2f}%;
                  left: calc({left_pct:.2f}% + 4px);
                  width: calc({width_pct:.2f}% - 8px);
                  border-left: 8px solid {ev['color']};
                ">
                  <div class="event-time">{ev['time_str']}</div>
                  <div class="event-title">{title}</div>
                </div>
                """
            )

        day_timelines_html.append(
            f"""
            <div class="day-timeline">
              {''.join(hour_lines_html)}
              {''.join(cards_html)}
            </div>
            """
        )

    all_day_row_html = (
        f"""
        <div class="all-day-row">
          <div class="all-day-label">ALL DAY</div>
          {''.join(all_day_cells_html)}
        </div>
        """
        if has_any_all_day
        else ""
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
    height: 100px;
    padding: 0 32px;
    border-bottom: 4px solid #000000;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-shrink: 0;
  }}
  .title-block h1 {{
    font-size: 42px;
    font-weight: 800;
    letter-spacing: -0.5px;
  }}
  .updated {{
    font-size: 19px;
    font-weight: 600;
    margin-top: 2px;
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

  /* Shared 8-column grid: 76px time axis + 7 equal days */
  .days-header-row,
  .all-day-row,
  .timeline-grid {{
    display: grid;
    grid-template-columns: 76px repeat(7, 1fr);
    width: 100%;
  }}

  .days-header-row {{
    border-bottom: 3px solid #000000;
    flex-shrink: 0;
  }}
  .time-corner {{
    border-right: 2px solid #000000;
    background: #FFFFFF;
  }}
  .day-header {{
    padding: 12px 8px;
    text-align: center;
    background: #FFFFFF;
    color: #000000;
    border-right: 2px solid #000000;
  }}
  .day-header:last-child {{ border-right: none; }}
  .day-name {{
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 1px;
  }}
  .day-num {{
    font-size: 38px;
    font-weight: 900;
    line-height: 1.05;
  }}

  .all-day-row {{
    border-bottom: 2px solid #000000;
    flex-shrink: 0;
  }}
  .all-day-label {{
    border-right: 2px solid #000000;
    font-size: 13px;
    font-weight: 800;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 4px;
  }}
  .all-day-cell {{
    border-right: 2px solid #000000;
    padding: 4px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}
  .all-day-cell:last-child {{ border-right: none; }}

  .timeline-grid {{
    flex: 1;
    position: relative;
    overflow: hidden;
  }}
  .time-axis {{
    position: relative;
    border-right: 2px solid #000000;
    background: #FFFFFF;
  }}
  .time-label {{
    position: absolute;
    right: 8px;
    font-size: 16px;
    font-weight: 800;
    transform: translateY(2px);
  }}
  .day-timeline {{
    position: relative;
    border-right: 2px solid #000000;
    height: 100%;
  }}
  .day-timeline:last-child {{ border-right: none; }}
  .hour-line {{
    position: absolute;
    left: 0;
    right: 0;
    border-top: 1px dashed #000000;
    opacity: 0.35;
    pointer-events: none;
  }}

  .event {{
    border: 2px solid #000000;
    overflow: hidden;
  }}
  .event.all-day {{
    padding: 4px 8px;
    font-size: 17px;
    font-weight: 800;
  }}
  .event.timed {{
    position: absolute;
    background: #FFFFFF;
    padding: 5px 8px;
    min-height: 54px;
    z-index: 2;
  }}
  .event-time {{
    font-size: 16px;
    font-weight: 800;
    line-height: 1.15;
    margin-bottom: 2px;
  }}
  .event-title {{
    font-size: 19px;
    font-weight: 700;
    line-height: 1.15;
    word-wrap: break-word;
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

  <div class="days-header-row">
    <div class="time-corner"></div>
    {''.join(day_headers_html)}
  </div>

  {all_day_row_html}

  <div class="timeline-grid">
    <div class="time-axis">
      {''.join(time_labels_html)}
    </div>
    {''.join(day_timelines_html)}
  </div>
</body>
</html>"""


def main():
    now = datetime.now(TIMEZONE)
    monday, start_dt, end_dt = get_week_bounds(now)
    all_day_by_day, timed_by_day = fetch_week_events(monday, start_dt, end_dt)
    html_content = build_html(now, monday, all_day_by_day, timed_by_day)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        page.set_content(html_content, wait_until="load")
        page.screenshot(path=OUTPUT_FILE, full_page=False)
        browser.close()

    print(f"Saved {OUTPUT_FILE} ({WIDTH}x{HEIGHT})")


if __name__ == "__main__":
    main()
