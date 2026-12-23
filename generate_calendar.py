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

# Layout switches (change True/False anytime)
ROLLING_7_DAYS = False       # False = Mon–Sun week | True = 7 days starting from Today
SHOW_NEXT_WEEK_STRIP = True  # True = compact 7-day preview strip along the bottom
MAX_NEXT_WEEK_ITEMS = 4      # Max events shown per day in the bottom strip

# Landscape (1600x1200) for reTerminal E1004
WIDTH = 1600
HEIGHT = 1200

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


def to_local_dt(dt_val: datetime) -> datetime:
    if dt_val.tzinfo is None:
        return dt_val.replace(tzinfo=TIMEZONE)
    return dt_val.astimezone(TIMEZONE)


def load_calendars():
    """Fetches and parses each .ics feed once."""
    loaded = []
    for cal_cfg in CALENDARS:
        url = cal_cfg["url"].strip()
        if not url:
            print(f"Skipping {cal_cfg['name']}: no URL provided.")
            continue
        try:
            resp = requests.get(url, timeout=20)
            resp.raise_for_status()
            cal = icalendar.Calendar.from_ical(resp.content)
            loaded.append((cal_cfg, cal))
        except Exception as exc:
            print(f"Warning: failed to load {cal_cfg['name']}: {exc}")
    return loaded


def extract_range_events(loaded_cals: list, start_date: date, num_days: int = 7):
    start_dt = datetime.combine(start_date, time.min, tzinfo=TIMEZONE)
    end_dt = start_dt + timedelta(days=num_days)

    all_day_by_day = {start_date + timedelta(days=i): [] for i in range(num_days)}
    timed_by_day = {start_date + timedelta(days=i): [] for i in range(num_days)}

    for cal_cfg, cal in loaded_cals:
        events = recurring_ical_events.of(cal).between(start_dt, end_dt)
        for ev in events:
            summary = str(ev.get("SUMMARY", "(No title)")).strip()
            dtstart = ev.get("DTSTART").dt
            dtend = ev.get("DTEND").dt if ev.get("DTEND") else None

            if isinstance(dtstart, date) and not isinstance(dtstart, datetime):
                ev_start_date = dtstart
                ev_end_date = dtend - timedelta(days=1) if isinstance(dtend, date) else dtstart
                cur = max(ev_start_date, start_date)
                last = min(ev_end_date, start_date + timedelta(days=num_days - 1))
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
                local_end = to_local_dt(dtend) if isinstance(dtend, datetime) else local_start + timedelta(hours=1)
                if local_end <= local_start:
                    local_end = local_start + timedelta(hours=1)

                ev_date = local_start.date()
                if ev_date in timed_by_day:
                    start_mins = local_start.hour * 60 + local_start.minute
                    end_mins = END_HOUR * 60 if local_end.date() > ev_date else (local_end.hour * 60 + local_end.minute)
                    timed_by_day[ev_date].append(
                        {
                            "title": summary,
                            "start_str": local_start.strftime("%H:%M"),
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
        vis_start = max(scale_start, min(ev["start_mins"], scale_end - 45))
        duration = max(45, ev["end_mins"] - ev["start_mins"])
        vis_end = min(scale_end, vis_start + duration)

        positioned.append(
            {
                **ev,
                "vis_start": vis_start,
                "vis_end": vis_end,
                "top_pct": (vis_start - scale_start) / TOTAL_MINUTES * 100,
                "height_pct": (vis_end - vis_start) / TOTAL_MINUTES * 100,
                "col": 0,
                "total_cols": 1,
            }
        )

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


def build_next_week_strip(next_start: date, next_all_day: dict, next_timed: dict) -> str:
    cells_html = []
    for i in range(7):
        d = next_start + timedelta(days=i)
        items = []
        for ev in next_all_day.get(d, []):
            items.append({"is_all_day": True, **ev})
        for ev in next_timed.get(d, []):
            items.append({"is_all_day": False, **ev})

        if len(items) > MAX_NEXT_WEEK_ITEMS:
            visible = items[: MAX_NEXT_WEEK_ITEMS - 1]
            overflow = len(items) - len(visible)
        else:
            visible = items
            overflow = 0

        item_divs = []
        for item in visible:
            title = html.escape(item["title"])
            if item["is_all_day"]:
                item_divs.append(
                    f'<div class="next-item all-day" style="background:{item["color"]}; color:{item["text_color"]};">{title}</div>'
                )
            else:
                item_divs.append(
                    f'<div class="next-item timed" style="border-left: 6px solid {item["color"]};">'
                    f'<span class="next-time">{item["start_str"]}</span> {title}</div>'
                )

        if overflow > 0:
            item_divs.append(f'<div class="next-more">+{overflow} more</div>')

        cells_html.append(
            f"""
            <div class="next-day-cell">
              <div class="next-day-header">{d.strftime('%a').upper()} {d.strftime('%d')}</div>
              {''.join(item_divs)}
            </div>
            """
        )

    return f"""
    <div class="next-week-row">
      <div class="next-week-label">NEXT<br/>WEEK</div>
      {''.join(cells_html)}
    </div>
    """


def build_html(
    now: datetime,
    start_date: date,
    all_day_by_day: dict,
    timed_by_day: dict,
    next_start: date | None = None,
    next_all_day: dict | None = None,
    next_timed: dict | None = None,
) -> str:
    today = now.date()
    end_date = start_date + timedelta(days=6)
    if start_date.year == end_date.year:
        week_range = f"{start_date.strftime('%b %d')} – {end_date.strftime('%b %d, %Y')}"
    else:
        week_range = f"{start_date.strftime('%b %d, %Y')} – {end_date.strftime('%b %d, %Y')}"

    mode_label = "Next 7 Days" if ROLLING_7_DAYS else "This Week"
    updated_str = f"{mode_label} • Updated {now.strftime('%a %H:%M')}"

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

    time_labels_html = []
    hour_lines_html = []
    for h in range(START_HOUR, END_HOUR + 1):
        pct = ((h - START_HOUR) * 60 / TOTAL_MINUTES) * 100
        if h < END_HOUR:
            time_labels_html.append(f'<div class="time-label" style="top:{pct:.2f}%;">{h:02d}:00</div>')
            hour_lines_html.append(f'<div class="hour-line" style="top:{pct:.2f}%;"></div>')

    day_headers_html = []
    all_day_cells_html = []
    day_timelines_html = []

    for i in range(7):
        d = start_date + timedelta(days=i)
        header_cls = "day-header today" if d == today else "day-header"
        day_headers_html.append(
            f"""
            <div class="{header_cls}">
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

    next_week_row_html = (
        build_next_week_strip(next_start, next_all_day or {}, next_timed or {})
        if (SHOW_NEXT_WEEK_STRIP and next_start is not None)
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
    height: 90px;
    padding: 0 32px;
    border-bottom: 4px solid #000000;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-shrink: 0;
  }}
  .title-block h1 {{
    font-size: 40px;
    font-weight: 800;
    letter-spacing: -0.5px;
  }}
  .updated {{
    font-size: 18px;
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
  .days-header-row,
  .all-day-row,
  .timeline-grid,
  .next-week-row {{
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
    padding: 10px 8px;
    text-align: center;
    background: #FFFFFF;
    color: #000000;
    border-right: 2px solid #000000;
    min-width: 0;
  }}
  .day-header.today {{
    background: #000000;
    color: #FFFFFF;
  }}
  .day-header:last-child {{ border-right: none; }}
  .day-name {{
    font-size: 19px;
    font-weight: 800;
    letter-spacing: 1px;
  }}
  .day-num {{
    font-size: 36px;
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
    min-width: 0;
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
    min-width: 0;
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
    font-size: 16px;
    font-weight: 800;
    white-space: nowrap;
    text-overflow: ellipsis;
  }}
  .event.timed {{
    position: absolute;
    background: #FFFFFF;
    padding: 4px 7px;
    min-height: 48px;
    z-index: 2;
  }}
  .event-time {{
    font-size: 15px;
    font-weight: 800;
    line-height: 1.15;
    margin-bottom: 2px;
  }}
  .event-title {{
    font-size: 18px;
    font-weight: 700;
    line-height: 1.15;
    word-wrap: break-word;
  }}
  .next-week-row {{
    height: 192px;
    border-top: 4px solid #000000;
    flex-shrink: 0;
    background: #FFFFFF;
  }}
  .next-week-label {{
    background: #000000;
    color: #FFFFFF;
    border-right: 2px solid #000000;
    font-size: 15px;
    font-weight: 900;
    letter-spacing: 0.5px;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    line-height: 1.25;
    padding: 6px;
  }}
  .next-day-cell {{
    border-right: 2px solid #000000;
    padding: 6px 6px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
    overflow: hidden;
  }}
  .next-day-cell:last-child {{ border-right: none; }}
  .next-day-header {{
    font-size: 16px;
    font-weight: 900;
    letter-spacing: 0.4px;
    padding-bottom: 3px;
    margin-bottom: 1px;
    border-bottom: 2px solid #000000;
  }}
  .next-item {{
    font-size: 15px;
    font-weight: 700;
    line-height: 1.2;
    padding: 3px 5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .next-item.all-day {{
    border: 1.5px solid #000000;
    font-weight: 800;
  }}
  .next-item.timed {{
    background: #FFFFFF;
    border-top: 1px solid #000000;
    border-right: 1px solid #000000;
    border-bottom: 1px solid #000000;
  }}
  .next-time {{
    font-weight: 900;
    margin-right: 3px;
  }}
  .next-more {{
    font-size: 14px;
    font-weight: 800;
    padding-left: 2px;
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

  {next_week_row_html}
</body>
</html>"""


def main():
    now = datetime.now(TIMEZONE)
    loaded_cals = load_calendars()

    if ROLLING_7_DAYS:
        start_date = now.date()
    else:
        start_date = (now - timedelta(days=now.weekday())).date()

    all_day_by_day, timed_by_day = extract_range_events(loaded_cals, start_date, num_days=7)

    if SHOW_NEXT_WEEK_STRIP:
        next_start = start_date + timedelta(days=7)
        next_all_day, next_timed = extract_range_events(loaded_cals, next_start, num_days=7)
    else:
        next_start, next_all_day, next_timed = None, {}, {}

    html_content = build_html(
        now,
        start_date,
        all_day_by_day,
        timed_by_day,
        next_start=next_start,
        next_all_day=next_all_day,
        next_timed=next_timed,
    )

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        page.set_content(html_content, wait_until="load")
        page.screenshot(path="calendar.png", full_page=False)
        print(f"Saved calendar.png ({WIDTH}x{HEIGHT})")
        browser.close()


if __name__ == "__main__":
    main()
