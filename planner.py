"""Orchestrator: fetches weather, scores destinations, returns ranked recommendations."""
from __future__ import annotations

from datetime import date, timedelta

from destinations import DESTINATIONS, TIER_2HR, TIER_4HR, TIER_6HR, TIER_LABELS
from scoring import score_destination, score_day, _norway_offset, get_sea_temp, _weather_summary_text
from weather_service import fetch_all_destinations


def get_upcoming_weekends(count: int = 3) -> list[tuple[date, ...]]:
    """Return the next `count` weekends as (friday, saturday, sunday) tuples."""
    today = date.today()
    days_until_friday = (4 - today.weekday()) % 7
    if today.weekday() == 5:  # Saturday
        days_until_friday = 6
    elif today.weekday() == 6:  # Sunday
        days_until_friday = 5

    weekends = []
    for i in range(count):
        fri = today + timedelta(days=days_until_friday + 7 * i)
        sat = fri + timedelta(days=1)
        sun = fri + timedelta(days=2)
        weekends.append((fri, sat, sun))
    return weekends


def _forecast_confidence(target_date: date) -> str:
    days_ahead = (target_date - date.today()).days
    if days_ahead <= 3:
        return "high"
    if days_ahead <= 6:
        return "medium"
    return "low"


def _day_summary(cloud_vals, precip_vals, temp_vals):
    """Compute sun_label, rain_label, avg_temp from lists of values."""
    avg_cloud = sum(cloud_vals) / len(cloud_vals) if cloud_vals else 50
    avg_precip = sum(precip_vals) / len(precip_vals) if precip_vals else 0
    avg_temp = sum(temp_vals) / len(temp_vals) if temp_vals else 10

    if avg_cloud < 30:
        sun_label = "Sunny"
        wx_icon = "\u2600\ufe0f"
    elif avg_cloud < 55:
        sun_label = "Some sun"
        wx_icon = "\u26c5"
    elif avg_cloud < 80:
        sun_label = "Mostly cloudy"
        wx_icon = "\u2601\ufe0f"
    else:
        sun_label = "Overcast"
        wx_icon = "\u2601\ufe0f"

    if avg_precip > 5:
        rain_label = "wet"
    elif avg_precip > 1:
        rain_label = "some rain"
    else:
        rain_label = "dry"

    return {
        "sun_label": sun_label,
        "wx_icon": wx_icon,
        "rain_label": rain_label,
        "avg_temp": round(avg_temp),
    }


def _direction_summaries(scored: list[dict]) -> list[dict]:
    """Compute average weather per direction, broken out by day (Fri/Sat/Sun)."""
    day_keys = ["fri", "sat", "sun"]
    dir_data = {}  # direction -> {day_key -> {cloud, precip, temp}}
    dir_scores = {}

    for rec in scored:
        direction = rec["dest"].get("direction", "")
        if not direction:
            continue
        if direction not in dir_data:
            dir_data[direction] = {dk: {"cloud": [], "precip": [], "temp": []} for dk in day_keys}
            dir_scores[direction] = []
        dir_scores[direction].append(rec["score"])
        for dk in day_keys:
            day = rec.get(dk, {})
            if day.get("cloud_pct") is not None:
                dir_data[direction][dk]["cloud"].append(day["cloud_pct"])
            if day.get("precip_mm") is not None:
                dir_data[direction][dk]["precip"].append(day["precip_mm"])
            if day.get("temp_high") is not None:
                dir_data[direction][dk]["temp"].append(day["temp_high"])

    dir_order = ["North", "Northeast", "East", "Southeast", "South", "Southwest"]
    dir_icons = {
        "North": "\u2b06\ufe0f", "Northeast": "\u2197\ufe0f",
        "East": "\u27a1\ufe0f", "Southeast": "\u2198\ufe0f",
        "South": "\u2b07\ufe0f", "Southwest": "\u2199\ufe0f",
    }

    summaries = []
    for d in dir_order:
        if d not in dir_data:
            continue
        scores = dir_scores[d]
        avg_score = sum(scores) / len(scores) if scores else 0

        days = {}
        for dk in day_keys:
            dd = dir_data[d][dk]
            days[dk] = _day_summary(dd["cloud"], dd["precip"], dd["temp"])

        summaries.append({
            "direction": d,
            "icon": dir_icons.get(d, ""),
            "avg_score": round(avg_score),
            "days": days,
        })

    return summaries


def get_recommendations(weekend_index: int = 0) -> dict:
    """Main entry point for weekend view. Returns structured recommendations."""
    weekends = get_upcoming_weekends(count=3)
    weekend_index = max(0, min(len(weekends) - 1, weekend_index))
    friday, saturday, sunday = weekends[weekend_index]

    weather_data = fetch_all_destinations(DESTINATIONS)

    scored = []
    for dest in DESTINATIONS:
        if dest["id"] not in weather_data:
            continue
        wd = weather_data[dest["id"]]
        result = score_destination(
            dest, wd["location"], wd.get("ocean"), saturday, sunday
        )
        # Also score Friday
        ts = wd["location"].get("properties", {}).get("timeseries", [])
        sun_exp = dest.get("sun_exposure", 1.0)
        from scoring import get_sea_temp
        fri_result = score_day(ts, friday, sun_exp)
        fri_sea = get_sea_temp(wd.get("ocean"), friday)
        from scoring import _weather_summary_text
        fri_summary_text = _weather_summary_text(
            fri_result["summary"], fri_sea, fri_result["timeline"], sun_exp
        )
        result["fri"] = {
            **(fri_result["summary"] or {}),
            "score": fri_result["score"],
            "sea_temp": fri_sea,
            "timeline": fri_result["timeline"],
            "timeline_text": fri_result["timeline_text"],
            "summary_text": fri_summary_text,
        }
        scored.append(result)

    # Group by tier
    tiers = []
    for tier_id in [TIER_2HR, TIER_4HR, TIER_6HR]:
        tier_results = [r for r in scored if r["dest"]["tier"] == tier_id]
        tier_results.sort(key=lambda r: r["score"], reverse=True)
        tiers.append({
            "tier_id": tier_id,
            "tier_label": TIER_LABELS[tier_id],
            "destinations": tier_results[:3],
        })

    return {
        "weekend": {
            "fri": friday,
            "sat": saturday,
            "sun": sunday,
            "label": f"{friday.strftime('%b %d')} \u2013 {sunday.strftime('%b %d')}",
        },
        "confidence": _forecast_confidence(friday),
        "tiers": tiers,
        "directions": _direction_summaries(scored),
        "loaded_count": len(scored),
        "total_count": len(DESTINATIONS),
    }


def _max_travel_minutes(n_days: int) -> int:
    """Max one-way travel time (drive + ferry) for an n-day trip: 1.5h per day."""
    return n_days * 90


def _total_travel(dest: dict) -> int:
    """Total one-way travel time in minutes (drive + ferry)."""
    return dest["drive_minutes"] + dest.get("ferry_minutes", 0)


def get_best_trips(n_days: int = 2) -> dict:
    """Find the best n-day trip windows in the next 9 days across all destinations.

    Returns the top 6 destination+window combos overall.
    """
    weather_data = fetch_all_destinations(DESTINATIONS)
    today = date.today()
    max_days = 9  # MET forecast horizon
    max_travel = _max_travel_minutes(n_days)

    all_options = []
    for dest in DESTINATIONS:
        if dest["id"] not in weather_data:
            continue
        if _total_travel(dest) > max_travel:
            continue
        wd = weather_data[dest["id"]]
        ts = wd["location"].get("properties", {}).get("timeseries", [])
        sun_exp = dest.get("sun_exposure", 1.0)

        # Try every possible starting day
        for start_offset in range(max_days - n_days + 1):
            start_date = today + timedelta(days=start_offset)
            day_scores = []
            day_results = []
            for d in range(n_days):
                day = start_date + timedelta(days=d)
                result = score_day(ts, day, sun_exp)
                day_scores.append(result["score"])
                from scoring import get_sea_temp, _weather_summary_text
                sea = get_sea_temp(wd.get("ocean"), day)
                summary_text = _weather_summary_text(
                    result["summary"], sea, result["timeline"], sun_exp
                )
                day_results.append({
                    "date": day,
                    "date_label": day.strftime("%a %b %d"),
                    **(result["summary"] or {}),
                    "score": result["score"],
                    "sea_temp": sea,
                    "timeline": result["timeline"],
                    "timeline_text": result["timeline_text"],
                    "summary_text": summary_text,
                })

            avg_score = sum(day_scores) / len(day_scores) if day_scores else 0
            # Consistency bonus
            if all(s >= 60 for s in day_scores):
                avg_score += 10

            all_options.append({
                "dest": dest,
                "start": start_date,
                "end": start_date + timedelta(days=n_days - 1),
                "label": f"{start_date.strftime('%a %b %d')} \u2013 {(start_date + timedelta(days=n_days-1)).strftime('%a %b %d')}",
                "score": round(avg_score, 1),
                "days": day_results,
            })

    all_options.sort(key=lambda x: x["score"], reverse=True)
    return {
        "n_days": n_days,
        "trips": all_options[:6],
        "confidence_note": "Forecasts beyond 3 days are less reliable",
    }


def get_top_windows(n_days: int = 2) -> dict:
    """Find the 3 best date windows, each with the 3 best destinations.

    A 'window' is a specific start_date. We pick the 3 best windows by
    average score across all destinations, then show top 3 destinations
    for each window. Drive time is capped at 1.5h per day of the trip.
    """
    weather_data = fetch_all_destinations(DESTINATIONS)
    today = date.today()
    max_days = 9
    max_travel = _max_travel_minutes(n_days)

    from scoring import get_sea_temp, _weather_summary_text

    window_scores = {}
    for start_offset in range(max_days - n_days + 1):
        start_date = today + timedelta(days=start_offset)
        window_key = start_date
        window_scores[window_key] = []

        for dest in DESTINATIONS:
            if dest["id"] not in weather_data:
                continue
            if _total_travel(dest) > max_travel:
                continue
            wd = weather_data[dest["id"]]
            ts = wd["location"].get("properties", {}).get("timeseries", [])
            sun_exp = dest.get("sun_exposure", 1.0)

            day_scores = []
            day_results = []
            for d in range(n_days):
                day = start_date + timedelta(days=d)
                result = score_day(ts, day, sun_exp)
                day_scores.append(result["score"])
                sea = get_sea_temp(wd.get("ocean"), day)
                summary_text = _weather_summary_text(
                    result["summary"], sea, result["timeline"], sun_exp
                )
                day_results.append({
                    "date": day,
                    "date_label": day.strftime("%a %b %d"),
                    **(result["summary"] or {}),
                    "score": result["score"],
                    "sea_temp": sea,
                    "timeline": result["timeline"],
                    "timeline_text": result["timeline_text"],
                    "summary_text": summary_text,
                })

            avg_score = sum(day_scores) / len(day_scores) if day_scores else 0
            if all(s >= 60 for s in day_scores):
                avg_score += 10

            window_scores[window_key].append({
                "dest": dest,
                "score": round(avg_score, 1),
                "days": day_results,
            })

    # Rank windows by their best average across top destinations
    ranked_windows = []
    for start_date, trips in window_scores.items():
        trips.sort(key=lambda x: x["score"], reverse=True)
        # Window quality = average of top 5 destinations
        top_scores = [t["score"] for t in trips[:5]]
        window_avg = sum(top_scores) / len(top_scores) if top_scores else 0
        end_date = start_date + timedelta(days=n_days - 1)
        ranked_windows.append({
            "start": start_date,
            "end": end_date,
            "label": f"{start_date.strftime('%a %b %d')} \u2013 {end_date.strftime('%a %b %d')}",
            "window_score": round(window_avg, 1),
            "confidence": _forecast_confidence(start_date),
            "destinations": trips[:3],
            "_all_trips": trips,  # kept for deduplication, removed later
        })

    ranked_windows.sort(key=lambda w: w["window_score"], reverse=True)

    # Deduplicate: avoid showing the same destination across multiple windows.
    # Each destination can appear in at most one window (the best one for it).
    used_dest_ids = set()
    deduped_windows = []
    for window in ranked_windows:
        filtered = [t for t in window["destinations"] if t["dest"]["id"] not in used_dest_ids]
        if len(filtered) < 3:
            # Backfill from the full list (still excluding used)
            all_unused = [t for t in window["_all_trips"] if t["dest"]["id"] not in used_dest_ids]
            all_unused.sort(key=lambda x: x["score"], reverse=True)
            filtered = all_unused[:3]
        if not filtered:
            continue
        for t in filtered:
            used_dest_ids.add(t["dest"]["id"])
        window["destinations"] = filtered
        del window["_all_trips"]
        deduped_windows.append(window)
        if len(deduped_windows) >= 3:
            break

    return {
        "n_days": n_days,
        "windows": deduped_windows,
    }


def get_best_for_dates(start_date: date, end_date: date) -> dict:
    """Find the best destinations for specific chosen dates."""
    weather_data = fetch_all_destinations(DESTINATIONS)
    n_days = (end_date - start_date).days + 1
    max_travel = _max_travel_minutes(n_days)

    results = []
    for dest in DESTINATIONS:
        if dest["id"] not in weather_data:
            continue
        if _total_travel(dest) > max_travel:
            continue
        wd = weather_data[dest["id"]]
        ts = wd["location"].get("properties", {}).get("timeseries", [])
        sun_exp = dest.get("sun_exposure", 1.0)

        day_scores = []
        day_results = []
        for d in range(n_days):
            day = start_date + timedelta(days=d)
            result = score_day(ts, day, sun_exp)
            day_scores.append(result["score"])
            sea = get_sea_temp(wd.get("ocean"), day)
            summary_text = _weather_summary_text(
                result["summary"], sea, result["timeline"], sun_exp
            )
            day_results.append({
                "date": day,
                "date_label": day.strftime("%a %b %d"),
                **(result["summary"] or {}),
                "score": result["score"],
                "sea_temp": sea,
                "timeline": result["timeline"],
                "timeline_text": result["timeline_text"],
                "summary_text": summary_text,
            })

        avg_score = sum(day_scores) / len(day_scores) if day_scores else 0
        if all(s >= 60 for s in day_scores):
            avg_score += 10

        results.append({
            "dest": dest,
            "score": round(avg_score, 1),
            "days": day_results,
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    label = f"{start_date.strftime('%a %b %d')} \u2013 {end_date.strftime('%a %b %d')}"
    return {
        "n_days": n_days,
        "start": start_date,
        "end": end_date,
        "label": label,
        "max_travel_min": max_travel,
        "trips": results[:9],
    }
