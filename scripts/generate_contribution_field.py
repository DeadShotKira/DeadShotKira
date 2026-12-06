#!/usr/bin/env python3
"""Generate an editorial SVG contribution field from GitHub's GraphQL calendar."""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

USERNAME = os.getenv("GITHUB_USERNAME", "DeadShotKira")
OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "contribution-field.svg"
API = "https://api.github.com/graphql"

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays { date contributionCount }
        }
      }
    }
  }
}
"""

PALETTE = ["#30312B", "#66503F", "#986044", "#C56A45", "#F0A17A"]


def fetch_calendar(token: str) -> dict:
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=365)
    variables = {
        "login": USERNAME,
        "from": start.isoformat().replace("+00:00", "Z"),
        "to": now.isoformat().replace("+00:00", "Z"),
    }
    payload = json.dumps({"query": QUERY, "variables": variables}).encode()
    request = Request(API, data=payload, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "system-files-contribution-field",
    })
    try:
        with urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub GraphQL request failed: {exc}") from exc
    if data.get("errors"):
        raise RuntimeError("GitHub GraphQL error: " + "; ".join(e.get("message", "Unknown error") for e in data["errors"]))
    user = data.get("data", {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{USERNAME}' was not found or is not accessible")
    return user["contributionsCollection"]["contributionCalendar"]


def level_for(count: int, thresholds: list[int]) -> int:
    if count <= 0:
        return 0
    if count <= thresholds[0]:
        return 1
    if count <= thresholds[1]:
        return 2
    if count <= thresholds[2]:
        return 3
    return 4


def build_svg(calendar: dict | None) -> str:
    width, height = 1160, 310
    weeks = calendar.get("weeks", []) if calendar else []
    total = calendar.get("totalContributions") if calendar else None
    if not weeks:
        # Draw a neutral calendar scaffold until the first authenticated sync.
        today = date.today()
        first_day = today - timedelta(days=364)
        first_day -= timedelta(days=(first_day.weekday() + 1) % 7)
        for week_index in range(53):
            week_days = []
            for day_index in range(7):
                current = first_day + timedelta(days=week_index * 7 + day_index)
                if current <= today:
                    week_days.append({"date": current.isoformat(), "contributionCount": 0})
            weeks.append({"contributionDays": week_days})
    days = [day for week in weeks for day in week.get("contributionDays", [])]
    positive = sorted(day["contributionCount"] for day in days if day.get("contributionCount", 0) > 0)
    if positive:
        n = len(positive)
        thresholds = [positive[max(0, int(n * q) - 1)] for q in (0.25, 0.50, 0.75)]
    else:
        thresholds = [1, 2, 3]

    # A compact 53-column calendar, with Sundays at the top like GitHub's graph.
    cell, gap, step = 9, 4, 13
    grid_x, grid_y = 88, 112
    grid_w = max(1, len(weeks)) * step - gap
    grid_h = 7 * step - gap
    month_labels = []
    seen_months = set()
    cells = []
    spark = []
    for wi, week in enumerate(weeks):
        week_total = 0
        for day in week.get("contributionDays", []):
            dt = date.fromisoformat(day["date"])
            count = int(day.get("contributionCount", 0))
            weekday = int(dt.weekday())
            # GitHub's contributionDays list starts on Sunday; weekday() uses Monday=0.
            row = (weekday + 1) % 7
            col = wi
            level = level_for(count, thresholds)
            x, y = grid_x + col * step, grid_y + row * step
            label = f'{dt.strftime("%b %d, %Y")}: {count} contribution' + ("s" if count != 1 else "")
            cells.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{PALETTE[level]}" stroke="#F4F0E8" stroke-opacity=".09"><title>{label}</title></rect>')
            week_total += count
            if dt.day <= 7 and dt.strftime("%Y-%m") not in seen_months:
                seen_months.add(dt.strftime("%Y-%m"))
                month_labels.append((x, dt.strftime("%b").upper()))
        spark.append(week_total)

    # Use the activity totals as a subtle pulse trace below the calendar.
    spark_path = ""
    if spark:
        max_value = max(spark) or 1
        points = []
        for i, value in enumerate(spark):
            x = grid_x + i * step + cell / 2
            y = 250 - (value / max_value) * 26
            points.append(f"{x:.1f},{y:.1f}")
        spark_path = "M" + " L".join(points)

    month_svg = "".join(
        f'<text x="{x}" y="93" fill="#B7B1A5" font-family="Courier New, monospace" font-size="10">{label}</text>'
        for x, label in month_labels
    )
    cell_svg = "".join(cells)
    total_display = f"{total:,}" if total is not None else "—"
    status = "LIVE CONTRIBUTION DATA" if total is not None else "AWAITING FIRST WORKFLOW SYNC"
    range_label = f'{days[0]["date"]}  —  {days[-1]["date"]}' if days else "365-DAY WINDOW"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">Contribution Field — {USERNAME}</title>
<desc id="desc">A custom 365-day contribution calendar with a weekly activity pulse, generated from GitHub contribution data.</desc>
<defs>
  <pattern id="papergrid" width="28" height="28" patternUnits="userSpaceOnUse"><path d="M28 0H0V28" fill="none" stroke="#F4F0E8" stroke-opacity=".035"/></pattern>
  <linearGradient id="trace" x1="0" y1="0" x2="1" y2="0"><stop stop-color="#B7C96B"/><stop offset=".5" stop-color="#D95D39"/><stop offset="1" stop-color="#F0A17A"/></linearGradient>
</defs>
<rect width="1160" height="310" fill="#171717"/>
<rect width="1160" height="310" fill="url(#papergrid)"/>
<rect x="18" y="18" width="1124" height="274" fill="none" stroke="#F4F0E8" stroke-opacity=".2"/>
<path d="M34 58H1126M34 274H1126" stroke="#D95D39" stroke-opacity=".6"/>
<text x="42" y="43" fill="#D95D39" font-family="Courier New, monospace" font-size="12" letter-spacing="2">FIELD / 004</text>
<text x="190" y="43" fill="#F4F0E8" font-family="Arial, Helvetica, sans-serif" font-size="18" font-weight="700" letter-spacing="1">A YEAR IN SIGNALS</text>
<text x="1114" y="42" text-anchor="end" fill="#B7C96B" font-family="Courier New, monospace" font-size="10" letter-spacing="1">{status}</text>
<text x="44" y="119" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">SUN</text>
<text x="44" y="132" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">MON</text>
<text x="44" y="145" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">TUE</text>
<text x="44" y="158" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">WED</text>
<text x="44" y="171" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">THU</text>
<text x="44" y="184" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">FRI</text>
<text x="44" y="197" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">SAT</text>
{month_svg}
{cell_svg}
<path d="{spark_path}" fill="none" stroke="url(#trace)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" opacity=".88"/>
<text x="44" y="270" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">WEEKLY ACTIVITY PULSE</text>
<g transform="translate(890 95)">
  <circle cx="115" cy="75" r="72" fill="none" stroke="#F4F0E8" stroke-opacity=".12"/>
  <circle cx="115" cy="75" r="54" fill="none" stroke="#D95D39" stroke-opacity=".55" stroke-dasharray="2 7"/>
  <circle cx="115" cy="75" r="34" fill="none" stroke="#B7C96B" stroke-opacity=".6"/>
  <path d="M115 0V150M40 75H190M62 22L168 128M168 22L62 128" stroke="#F4F0E8" stroke-opacity=".14"/>
  <circle cx="115" cy="75" r="6" fill="#D95D39"/>
  <circle cx="168" cy="40" r="4" fill="#B7C96B"/>
  <circle cx="66" cy="115" r="3" fill="#F0A17A"/>
</g>
<text x="890" y="252" fill="#F4F0E8" font-family="Arial, Helvetica, sans-serif" font-size="30" font-weight="800">{total_display}</text>
<text x="1002" y="250" fill="#D95D39" font-family="Courier New, monospace" font-size="9" letter-spacing="1">CONTRIBUTIONS</text>
<text x="890" y="270" fill="#B7B1A5" font-family="Courier New, monospace" font-size="9">{range_label}</text>
</svg>"""


def main() -> None:
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token:
        raise SystemExit("Missing GH_TOKEN or GITHUB_TOKEN. Add a GH_TOKEN repository secret with read:user access.")
    calendar = fetch_calendar(token)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(build_svg(calendar), encoding="utf-8")
    print(f"Wrote {OUTPUT} ({calendar.get('totalContributions', 0)} contributions in the selected year).")

if __name__ == "__main__":
    main()
