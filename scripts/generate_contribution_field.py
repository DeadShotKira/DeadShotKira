#!/usr/bin/env python3
"""Generate the System Files contribution SVG from GitHub's GraphQL calendar.

The contribution calendar is fetched in small date windows to avoid GraphQL
resource limits on year-long contributionCalendar queries.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USERNAME = os.getenv("GITHUB_USERNAME", "DeadShotKira")
OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "contribution-field.svg"
API = "https://api.github.com/graphql"
WINDOW_DAYS = 150

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  viewer { login }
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


def _request_calendar(token: str, start_day: date, end_day: date) -> dict:
    """Fetch one bounded contribution-calendar window."""
    start_dt = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end_day, time(23, 59, 59), tzinfo=timezone.utc)
    variables = {
        "login": USERNAME,
        "from": start_dt.isoformat().replace("+00:00", "Z"),
        "to": end_dt.isoformat().replace("+00:00", "Z"),
    }
    payload = json.dumps({"query": QUERY, "variables": variables}).encode("utf-8")
    request = Request(
        API,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "system-files-contribution-field",
        },
    )
    try:
        with urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")[:1200]
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {details}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub GraphQL request failed: {exc}") from exc

    if data.get("errors"):
        messages = "; ".join(error.get("message", "Unknown GraphQL error") for error in data["errors"])
        raise RuntimeError(f"GitHub GraphQL error for {start_day} through {end_day}: {messages}")

    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{USERNAME}' was not found or is not accessible")

    viewer = (data.get("data") or {}).get("viewer") or {}
    viewer_login = viewer.get("login")
    if viewer_login and viewer_login.casefold() != USERNAME.casefold():
        print(
            f"WARNING: GH_TOKEN belongs to '{viewer_login}', not '{USERNAME}'. "
            "Public contributions can still be read, but private contribution totals may be incomplete."
        )

    return user["contributionsCollection"]["contributionCalendar"]


def fetch_calendar(token: str) -> dict:
    """Fetch the latest 365 days as three small windows and merge by date."""
    end_day = datetime.now(timezone.utc).date()
    start_day = end_day - timedelta(days=364)
    contributions_by_date: dict[date, int] = {}

    cursor = start_day
    window_number = 1
    while cursor <= end_day:
        window_end = min(cursor + timedelta(days=WINDOW_DAYS - 1), end_day)
        print(f"Fetching contribution window {window_number}: {cursor} to {window_end}")
        calendar = _request_calendar(token, cursor, window_end)

        for week in calendar.get("weeks", []):
            for day_data in week.get("contributionDays", []):
                contribution_date = date.fromisoformat(day_data["date"])
                if start_day <= contribution_date <= end_day:
                    count = int(day_data.get("contributionCount", 0))
                    # Date windows are disjoint; max also makes any API boundary
                    # duplication harmless if a response includes a shared week.
                    contributions_by_date[contribution_date] = max(
                        contributions_by_date.get(contribution_date, 0), count
                    )

        cursor = window_end + timedelta(days=1)
        window_number += 1

    # Rebuild complete Sunday-to-Saturday columns for a consistent 53-week field.
    first_sunday = start_day - timedelta(days=(start_day.weekday() + 1) % 7)
    weeks = []
    week_start = first_sunday
    while week_start <= end_day:
        week_days = []
        for offset in range(7):
            current = week_start + timedelta(days=offset)
            if start_day <= current <= end_day:
                week_days.append({
                    "date": current.isoformat(),
                    "contributionCount": contributions_by_date.get(current, 0),
                })
        if week_days:
            weeks.append({"contributionDays": week_days})
        week_start += timedelta(days=7)

    expected_days = (end_day - start_day).days + 1
    actual_days = sum(len(week["contributionDays"]) for week in weeks)
    if actual_days != expected_days:
        raise RuntimeError(f"Incomplete contribution data: received {actual_days} of {expected_days} days")

    total = sum(day["contributionCount"] for week in weeks for day in week["contributionDays"])
    print(f"Merged {actual_days} days; {total} contributions in the selected year.")
    return {"weeks": weeks, "totalContributions": total}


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


def build_svg(calendar: dict) -> str:
    weeks = calendar.get("weeks", [])
    if not weeks:
        raise ValueError("The contribution calendar is empty; refusing to draw a fake zero-activity field.")

    width, height = 1160, 310
    days = [day for week in weeks for day in week.get("contributionDays", [])]
    total = int(calendar.get("totalContributions", 0))
    positive = sorted(int(day.get("contributionCount", 0)) for day in days if int(day.get("contributionCount", 0)) > 0)
    if positive:
        n = len(positive)
        thresholds = [positive[max(0, int(n * q) - 1)] for q in (0.25, 0.50, 0.75)]
    else:
        thresholds = [1, 2, 3]

    cell, gap, step = 9, 4, 13
    grid_x, grid_y = 88, 112
    month_labels = []
    seen_months = set()
    cells = []
    spark = []

    for week_index, week in enumerate(weeks):
        week_total = 0
        for day_data in week.get("contributionDays", []):
            current = date.fromisoformat(day_data["date"])
            count = int(day_data.get("contributionCount", 0))
            row = (current.weekday() + 1) % 7  # Sunday at the top.
            x = grid_x + week_index * step
            y = grid_y + row * step
            label = f'{current.strftime("%b %d, %Y")}: {count} contribution' + ("s" if count != 1 else "")
            cells.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
                f'fill="{PALETTE[level_for(count, thresholds)]}" '
                f'stroke="#F4F0E8" stroke-opacity=".09"><title>{label}</title></rect>'
            )
            week_total += count
            month_key = current.strftime("%Y-%m")
            if current.day <= 7 and month_key not in seen_months:
                seen_months.add(month_key)
                month_labels.append((x, current.strftime("%b").upper()))
        spark.append(week_total)

    spark_path = ""
    if spark:
        max_value = max(spark) or 1
        points = []
        for index, value in enumerate(spark):
            x = grid_x + index * step + cell / 2
            y = 250 - (value / max_value) * 26
            points.append(f"{x:.1f},{y:.1f}")
        spark_path = "M" + " L".join(points)

    month_svg = "".join(
        f'<text x="{x}" y="93" fill="#B7B1A5" font-family="Courier New, monospace" font-size="10">{label}</text>'
        for x, label in month_labels
    )
    cell_svg = "".join(cells)
    total_display = f"{total:,}"
    status = "LIVE CONTRIBUTION DATA" if total > 0 else "NO CONTRIBUTIONS IN RANGE"
    range_label = f'{days[0]["date"]}  —  {days[-1]["date"]}'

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
    token = os.getenv("GH_TOKEN")
    if not token:
        raise SystemExit(
            "Missing GH_TOKEN. Add a repository Actions secret named GH_TOKEN "
            "containing a GitHub personal access token with read:user access."
        )

    calendar = fetch_calendar(token)
    svg = build_svg(calendar)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(svg, encoding="utf-8")
    print(f"Updated {OUTPUT} with {calendar['totalContributions']:,} contributions.")


if __name__ == "__main__":
    main()
