"""Data export helpers (tidy CSV, JSON, and R analysis bundle) for TimeStats."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


def export_sessions_csv(sessions: list[dict[str, Any]], dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "id",
        "date",
        "start_iso",
        "end_iso",
        "start_ts",
        "end_ts",
        "hour_of_day",
        "weekday",
        "duration_sec",
        "active_sec",
        "idle_sec",
        "app_name",
        "app_display",
        "is_browser",
        "site_domain",
        "site_url",
        "page_title",
        "window_title",
        "category",
        "was_idle",
    ]
    with open(dest, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for s in sessions:
            dt_start = datetime.fromtimestamp(float(s["start_ts"]))
            dt_end = datetime.fromtimestamp(float(s["end_ts"]))
            writer.writerow(
                {
                    "id": s.get("id", ""),
                    "date": dt_start.strftime("%Y-%m-%d"),
                    "start_iso": dt_start.isoformat(timespec="seconds"),
                    "end_iso": dt_end.isoformat(timespec="seconds"),
                    "start_ts": f"{float(s['start_ts']):.3f}",
                    "end_ts": f"{float(s['end_ts']):.3f}",
                    "hour_of_day": dt_start.hour,
                    "weekday": dt_start.strftime("%a"),
                    "duration_sec": f"{float(s['duration_sec']):.3f}",
                    "active_sec": f"{float(s['active_sec']):.3f}",
                    "idle_sec": f"{float(s['idle_sec']):.3f}",
                    "app_name": s.get("app_name", ""),
                    "app_display": s.get("app_display", ""),
                    "is_browser": s.get("is_browser", 0),
                    "site_domain": s.get("site_domain") or "",
                    "site_url": s.get("site_url") or "",
                    "page_title": s.get("page_title") or "",
                    "window_title": s.get("window_title") or "",
                    "category": s.get("category") or "Other",
                    "was_idle": s.get("was_idle", 0),
                }
            )
    return dest


def export_open_intervals_csv(intervals: list[dict[str, Any]], dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "id",
        "app_name",
        "app_display",
        "category",
        "opened_iso",
        "closed_iso",
        "start_ts",
        "end_ts",
        "duration_sec",
        "max_windows",
        "is_open",
    ]
    with open(dest, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for iv in intervals:
            dt_s = datetime.fromtimestamp(float(iv["start_ts"]))
            dt_e = datetime.fromtimestamp(float(iv["end_ts"]))
            writer.writerow(
                {
                    "id": iv.get("id", ""),
                    "app_name": iv.get("app_name", ""),
                    "app_display": iv.get("app_display", ""),
                    "category": iv.get("category", "Other"),
                    "opened_iso": dt_s.isoformat(timespec="seconds"),
                    "closed_iso": dt_e.isoformat(timespec="seconds"),
                    "start_ts": f"{float(iv['start_ts']):.3f}",
                    "end_ts": f"{float(iv['end_ts']):.3f}",
                    "duration_sec": f"{float(iv['duration_sec']):.3f}",
                    "max_windows": iv.get("max_windows", 1),
                    "is_open": iv.get("is_open", 0),
                }
            )
    return dest


def export_json_bundle(
    sessions: list[dict[str, Any]],
    open_intervals: list[dict[str, Any]],
    site_intervals: list[dict[str, Any]],
    dest: Path,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "focus_sessions_count": len(sessions),
        "app_open_intervals_count": len(open_intervals),
        "site_open_intervals_count": len(site_intervals),
        "focus_sessions": sessions,
        "app_open_intervals": open_intervals,
        "site_open_intervals": site_intervals,
    }
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return dest


def export_r_analysis_bundle(
    sessions: list[dict[str, Any]],
    open_intervals: list[dict[str, Any]],
    dest_dir: Path,
) -> tuple[Path, Path, Path]:
    """Export sessions CSV, open-intervals CSV, and an R script for statistical analysis."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    sess_csv = export_sessions_csv(sessions, dest_dir / "timestats_sessions.csv")
    open_csv = export_open_intervals_csv(open_intervals, dest_dir / "timestats_app_open_intervals.csv")
    r_script = dest_dir / "timestats_analysis.R"
    r_code = f"""# TimeStats Exploratory & Inferential Analysis Script
# Generated: {datetime.now().isoformat(timespec="seconds")}

sessions <- read.csv("{sess_csv.name}", stringsAsFactors = FALSE)
open_ivs <- read.csv("{open_csv.name}", stringsAsFactors = FALSE)

cat("Total sessions:", nrow(sessions), "\\n")
cat("Total active hours:", round(sum(sessions$active_sec) / 3600, 3), "\\n")
cat("Total open-window hours:", round(sum(open_ivs$duration_sec) / 3600, 3), "\\n\\n")

# Summary stats of active session duration (seconds)
dur <- sessions$active_sec[sessions$active_sec > 0]
cat("Session Duration Summary (sec):\\n")
print(summary(dur))
cat("SD:", sd(dur), "IQR:", IQR(dur), "\\n\\n")

# Aggregate by App
app_agg <- aggregate(active_sec ~ app_display, data = sessions, FUN = function(x) c(
  n = length(x),
  total_min = sum(x) / 60,
  mean_sec = mean(x),
  median_sec = median(x),
  sd_sec = sd(x)
))
print(head(app_agg[order(-app_agg$active_sec[, "total_min"]), ], 15))

# Aggregate by Website Domain
web <- subset(sessions, nzchar(site_domain))
if (nrow(web) > 0) {{
  web_agg <- aggregate(active_sec ~ site_domain, data = web, FUN = function(x) c(
    visits = length(x),
    total_min = sum(x) / 60,
    median_sec = median(x)
  ))
  cat("\\nTop Websites:\\n")
  print(head(web_agg[order(-web_agg$active_sec[, "total_min"]), ], 15))
}}

# Log-normal Q-Q plot
if (length(dur) >= 3) {{
  png("timestats_log_qq.png", width = 900, height = 600)
  qqnorm(log(dur), main = "Log-Normal Q-Q Plot of Active Session Durations")
  qqline(log(dur), col = "steelblue", lwd = 2)
  dev.off()
}}
"""
    r_script.write_text(r_code, encoding="utf-8")
    return sess_csv, open_csv, r_script
