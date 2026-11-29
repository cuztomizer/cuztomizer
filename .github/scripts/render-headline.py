#!/usr/bin/env python3
"""Render github-headline.svg with past-year GitHub totals.

Uses contributionsCollection for the last 365 days in America/New_York:
public commits plus private/restricted contributions. Streaks use the
contribution calendar (two prior years are stitched in so a long streak
is not clipped at the 365-day boundary). Repository names are never
requested or written.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
import xml.sax.saxutils
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

LOGIN = "cuztomizer"
TZ = ZoneInfo("America/New_York")
OUTPUT = Path("github-headline.svg")
ACCENT = "#6B8E23"
BG = "#0d1117"
BORDER = "#30363d"
MUTED = "#8b949e"
TEXT = "#e6edf3"
LINE = "#21262d"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
GRAPHQL_URL = "https://api.github.com/graphql"
STREAK_YEARS = 2  # additional years before the past-year window, for best streak


QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
      totalRepositoriesWithContributedCommits
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
            date
          }
        }
      }
    }
    repositoriesContributedTo(
      first: 1
      contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, PULL_REQUEST_REVIEW, REPOSITORY]
      includeUserRepositories: true
    ) {
      totalCount
    }
  }
}
"""


def fail(message: str, code: int = 1) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(code)


def token() -> str:
    value = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not value:
        fail("METRICS_TOKEN or GITHUB_TOKEN is required.")
    return value


def window_365(end_day: date) -> tuple[datetime, datetime]:
    start_day = end_day - timedelta(days=364)
    start = datetime(start_day.year, start_day.month, start_day.day, 0, 0, 0, tzinfo=TZ)
    end = datetime(end_day.year, end_day.month, end_day.day, 23, 59, 59, tzinfo=TZ)
    return start, end


def graphql(auth: str, variables: dict) -> dict:
    body = json.dumps({"query": QUERY, "variables": variables}).encode()
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"bearer {auth}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "cuztomizer-headline-metrics",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as exc:
        fail(f"GitHub GraphQL HTTP {exc.code}")
    except urllib.error.URLError as exc:
        fail(f"GitHub GraphQL request failed: {exc.reason}")
    if payload.get("errors"):
        messages = "; ".join(
            str(err.get("message", "unknown error")) for err in payload["errors"]
        )
        fail(f"GitHub GraphQL error: {messages}")
    data = payload.get("data") or {}
    if not data.get("user"):
        fail("GitHub GraphQL returned no user.")
    return data


def calendar_days(collection: dict) -> list[tuple[date, int]]:
    days = []
    for week in collection["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            days.append((date.fromisoformat(day["date"]), int(day["contributionCount"])))
    return days


def merge_days(*series: list[tuple[date, int]]) -> list[tuple[date, int]]:
    by_date: dict[date, int] = {}
    for seq in series:
        for day, count in seq:
            by_date[day] = count
    return [(key, by_date[key]) for key in sorted(by_date)]


def best_streak(days: list[tuple[date, int]]) -> int:
    best = run = 0
    previous: date | None = None
    for day, count in days:
        if previous is not None and day != previous + timedelta(days=1):
            run = 0
        if count > 0:
            run += 1
            if run > best:
                best = run
        else:
            run = 0
        previous = day
    return best


def current_streak(days: list[tuple[date, int]], today: date) -> int:
    if not days:
        return 0
    by_date = dict(days)
    cursor = today
    # If today has no contributions yet, keep the streak ending yesterday
    # because the day is still in progress.
    if by_date.get(cursor, 0) == 0:
        cursor = cursor - timedelta(days=1)
    run = 0
    while by_date.get(cursor, 0) > 0:
        run += 1
        cursor = cursor - timedelta(days=1)
    return run


def fmt_int(n: int) -> str:
    return f"{n:,}"


def fmt_date(d: date) -> str:
    return d.strftime("%b %-d, %Y")


def esc(text: str) -> str:
    return xml.sax.saxutils.escape(text, {"'": "&apos;", '"': "&quot;"})


def render_svg(stats: dict) -> str:
    commits = fmt_int(stats["commits"])
    repos = fmt_int(stats["repos"])
    current = fmt_int(stats["current_streak"])
    best = fmt_int(stats["best_streak"])
    timeframe = stats["timeframe"]
    title = f"{commits} commits in the past year"
    desc = (
        f"{commits} commits in the past year ({timeframe}). "
        f"{repos} repositories contributed to, "
        f"{current}-day current streak, {best}-day best streak."
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="850" height="250" viewBox="0 0 850 250" role="img" aria-labelledby="title desc">
  <title id="title">{esc(title)}</title>
  <desc id="desc">{esc(desc)}</desc>
  <defs>
    <clipPath id="card">
      <rect width="850" height="250" rx="12" ry="12"/>
    </clipPath>
  </defs>
  <g clip-path="url(#card)">
    <rect width="850" height="250" fill="{BG}"/>
    <rect width="850" height="4" fill="{ACCENT}"/>
  </g>
  <rect x="0.5" y="0.5" width="849" height="249" rx="12" ry="12" fill="none" stroke="{BORDER}" stroke-width="1"/>
  <text x="425" y="40" text-anchor="middle" fill="{MUTED}" font-family="{FONT}" font-size="13" letter-spacing="0.8">{esc(timeframe)}</text>
  <text x="425" y="118" text-anchor="middle" fill="{ACCENT}" font-family="{FONT}" font-size="72" font-weight="700">{esc(commits)}</text>
  <text x="425" y="150" text-anchor="middle" fill="{TEXT}" font-family="{FONT}" font-size="15" font-weight="600" letter-spacing="2.2">COMMITS IN THE PAST YEAR</text>
  <line x1="80" y1="178" x2="770" y2="178" stroke="{LINE}" stroke-width="1"/>
  <text x="185" y="214" text-anchor="middle" fill="{TEXT}" font-family="{FONT}" font-size="28" font-weight="700">{esc(repos)}</text>
  <text x="185" y="234" text-anchor="middle" fill="{MUTED}" font-family="{FONT}" font-size="12">Repos contributed to</text>
  <text x="425" y="214" text-anchor="middle" fill="{TEXT}" font-family="{FONT}" font-size="28" font-weight="700">{esc(current)} days</text>
  <text x="425" y="234" text-anchor="middle" fill="{MUTED}" font-family="{FONT}" font-size="12">Current streak</text>
  <text x="665" y="214" text-anchor="middle" fill="{TEXT}" font-family="{FONT}" font-size="28" font-weight="700">{esc(best)} days</text>
  <text x="665" y="234" text-anchor="middle" fill="{MUTED}" font-family="{FONT}" font-size="12">Best streak</text>
</svg>
"""


def collect(auth: str) -> dict:
    today = datetime.now(TZ).date()
    start, end = window_365(today)
    current = graphql(
        auth, {"login": LOGIN, "from": start.isoformat(), "to": end.isoformat()}
    )
    collection = current["user"]["contributionsCollection"]
    commits = int(collection["totalCommitContributions"]) + int(
        collection["restrictedContributionsCount"]
    )
    repos = int(current["user"]["repositoriesContributedTo"]["totalCount"])
    day_series = [calendar_days(collection)]

    prior_end_day = start.date() - timedelta(days=1)
    for _ in range(STREAK_YEARS):
        prior_start, prior_end = window_365(prior_end_day)
        prior = graphql(
            auth,
            {
                "login": LOGIN,
                "from": prior_start.isoformat(),
                "to": prior_end.isoformat(),
            },
        )
        day_series.append(calendar_days(prior["user"]["contributionsCollection"]))
        prior_end_day = prior_start.date() - timedelta(days=1)

    days = merge_days(*day_series)
    timeframe = (
        f"Past 12 months  ·  {fmt_date(start.date())} – {fmt_date(end.date())}"
    )
    return {
        "commits": commits,
        "repos": repos,
        "current_streak": current_streak(days, today),
        "best_streak": best_streak(days),
        "timeframe": timeframe,
        "from": start.date().isoformat(),
        "to": end.date().isoformat(),
    }


def write_svg(svg: str, path: Path) -> None:
    data = svg if svg.endswith("\n") else svg + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="github-headline.", suffix=".svg", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> None:
    stats = collect(token())
    write_svg(render_svg(stats), OUTPUT)
    # Counts only — never tokens or repository names.
    print(
        f"Wrote {OUTPUT} | {stats['commits']} commits | "
        f"{stats['repos']} repos | current {stats['current_streak']} | "
        f"best {stats['best_streak']} | {stats['from']} to {stats['to']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
