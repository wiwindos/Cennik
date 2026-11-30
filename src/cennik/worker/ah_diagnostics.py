"""Local, bounded archives of passive auction API observations; no network calls."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from ahledger.util import atomic_json, atomic_write

COUNTERS = (
    "calls", "responses", "failed_responses", "timeouts", "api_errors", "interrupted", "ambiguous_results",
    "unmatched_results", "sent", "queued", "dropped", "wire_responses", "ready_events",
    "show_errors", "open_ms", "busy_ms", "unobserved_ms", "latency_count", "latency_sum_ms", "latency_max_ms",
)
BOUNDS = (50, 100, 250, 500, 1000, 2000, 5000, 10000, 30000)


def rows(value):
    return value if isinstance(value, list) else []


def number(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**53 - 1


def counts(value):
    return {str(k)[:100]: v for k, v in list(value.items())[:64] if number(v)} if isinstance(value, dict) else {}


def clean_minute(row, cutoff, now):
    if not isinstance(row, dict) or not number(row.get("minute")) or not cutoff <= row["minute"] <= now + 60:
        return None
    return {"minute": row["minute"], **{key: row.get(key, 0) for key in COUNTERS if number(row.get(key, 0))},
            **{key: counts(row.get(key)) for key in ("by_api", "by_source", "latency_histogram")}}


def clean_request(row, cutoff, now):
    if (not isinstance(row, dict) or not number(row.get("id")) or not number(row.get("at"))
            or not cutoff <= row["at"] <= now + 60 or not isinstance(row.get("session"), str)):
        return None
    result = {key: row[key][:120] for key in ("session", "api", "source", "outcome", "event")
              if isinstance(row.get(key), str)}
    result.update({key: row[key] for key in ("id", "at", "elapsed_ms", "item_id") if number(row.get(key))})
    result["fast"] = row.get("fast") is True
    return result


def approximate_p95(row):
    histogram = row.get("latency_histogram", {})
    target = (sum(histogram.values()) * 95 + 99) // 100
    if not target:
        return ""
    total = 0
    for bound in (*BOUNDS, "over_30000"):
        total += histogram.get(str(bound), 0)
        if total >= target:
            return bound
    return ""


def minute_csv(minutes):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("minute_utc", *COUNTERS, "mean_response_ms", "p95_response_ms_upper_bound", "by_api", "by_source"))
    for row in minutes:
        mean = round(row.get("latency_sum_ms", 0) / row["latency_count"], 2) if row.get("latency_count") else ""
        writer.writerow((datetime.fromtimestamp(row["minute"], UTC).isoformat(),
                         *(row.get(key, 0) for key in COUNTERS), mean, approximate_p95(row),
                         json.dumps(row.get("by_api", {}), sort_keys=True), json.dumps(row.get("by_source", {}), sort_keys=True)))
    return output.getvalue().encode("utf-8-sig")


class AuctionDiagnostics:
    def __init__(self, root: Path):
        self.root = root / "auction-requests"
        self.error = ""
        self.last_saved = None

    def capture(self, account, data, stamp):
        """Called only after a stable SavedVariables read, independently of delivery."""
        if not isinstance(data, dict) or data.get("format_version") != 1 or not isinstance(data.get("profiles"), dict):
            return
        now = int(time.time())
        cutoff = now - 14 * 86400
        try:
            for scope, profile in list(data["profiles"].items())[:8]:
                if not isinstance(profile, dict):
                    continue
                identity = {key: profile[key][:200] for key in ("realm", "character", "market", "addon_version", "game_version")
                            if isinstance(profile.get(key), str)}
                digest = hashlib.sha256((account + "\0" + str(scope)).encode()).hexdigest()[:24]
                path = self.root / (digest + ".json")
                previous = json.loads(path.read_text("utf-8")) if path.exists() else {}
                if previous.get("saved_mtime_ns", 0) > stamp[1]:
                    continue
                minutes = {row["minute"]: row for raw in rows(previous.get("minutes"))
                           if (row := clean_minute(raw, cutoff, now)) is not None}
                for raw in rows(profile.get("minutes"))[-1440:]:
                    if (row := clean_minute(raw, cutoff, now)) is not None:
                        minutes[row["minute"]] = row
                requests = {(row["session"], row["id"]): row for raw in rows(previous.get("requests"))
                            if (row := clean_request(raw, cutoff, now)) is not None}
                for raw in rows(profile.get("requests"))[-1000:]:
                    if (row := clean_request(raw, cutoff, now)) is not None:
                        requests[row["session"], row["id"]] = row
                minute_rows = sorted(minutes.values(), key=lambda row: row["minute"])[-20160:]
                request_rows = sorted(requests.values(), key=lambda row: (row["at"], row["id"]))[-5000:]
                archive = {"format_version": 1, "identity": identity, "saved_at": now, "saved_mtime_ns": stamp[1],
                           "minutes": minute_rows, "requests": request_rows,
                           "measurement": "Observed API calls; response event latency, not server CPU load or pure network RTT"}
                atomic_json(path, archive)
                atomic_write(path.with_suffix(".csv"), minute_csv(minute_rows))
                self.last_saved = now
            self.error = ""
        except Exception:
            # Telemetry failure must not stop trading or saved-data delivery.
            self.error = "Не удалось сохранить диагностику запросов аукциона"

    def report(self):
        return {"folder": str(self.root), "profiles": sum(1 for _ in self.root.glob("*.json")),
                "last_saved": self.last_saved, "error": self.error}
