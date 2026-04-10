"""Weather scoring algorithm for ranking destinations. Sun is king."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from config import (
    DAYTIME_END_HOUR,
    DAYTIME_START_HOUR,
    MIN_SWIM_AIR_TEMP,
    MIN_SWIM_SEA_TEMP,
    SATURDAY_WEIGHT,
    SUNDAY_WEIGHT,
    WEIGHT_CLOUD,
    WEIGHT_PRECIP,
    WEIGHT_TEMP,
    WEIGHT_UV,
    WEIGHT_WIND,
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _linear(val: float, lo: float, hi: float, score_lo: float, score_hi: float) -> float:
    if hi == lo:
        return score_hi
    t = _clamp((val - lo) / (hi - lo), 0.0, 1.0)
    return score_lo + t * (score_hi - score_lo)


def _score_precip(mm: float) -> float:
    return _linear(mm, 0.0, 10.0, WEIGHT_PRECIP, 0.0)


def _score_temp(temp_c: float) -> float:
    if temp_c < 5:
        return 0.0
    if temp_c < 10:
        return _linear(temp_c, 5, 10, 0, 5)
    if temp_c <= 18:
        return _linear(temp_c, 10, 18, 5, WEIGHT_TEMP)
    if temp_c <= 24:
        return WEIGHT_TEMP
    if temp_c <= 30:
        return _linear(temp_c, 24, 30, WEIGHT_TEMP, 12)
    return 12.0


def _score_cloud(pct: float) -> float:
    # Non-linear: clear sky is disproportionately rewarded
    if pct <= 20:
        return WEIGHT_CLOUD  # full sun
    if pct <= 50:
        return _linear(pct, 20, 50, WEIGHT_CLOUD, WEIGHT_CLOUD * 0.6)
    return _linear(pct, 50, 100, WEIGHT_CLOUD * 0.6, 0.0)


def _score_wind(ms: float) -> float:
    if ms <= 3:
        return WEIGHT_WIND
    if ms <= 8:
        return _linear(ms, 3, 8, WEIGHT_WIND, 4)
    if ms <= 15:
        return _linear(ms, 8, 15, 4, 0)
    return 0.0


def _score_uv(uv: float) -> float:
    if uv <= 1:
        return 2
    if uv <= 4:
        return _linear(uv, 1, 4, 2, 6)
    if uv <= 7:
        return _linear(uv, 4, 7, 6, WEIGHT_UV)
    return _linear(uv, 7, 11, WEIGHT_UV, 8)


def _norway_offset(dt) -> int:
    """Return UTC offset for Norway: +2 in summer (late March-late Oct), +1 otherwise."""
    if isinstance(dt, datetime):
        year = dt.year
        d = dt.date()
    else:
        year = dt.year
        d = dt
    mar31 = date(year, 3, 31)
    dst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
    oct31 = date(year, 10, 31)
    dst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
    if dst_start <= d < dst_end:
        return 2
    return 1


def _filter_daytime_hours(timeseries: list[dict], target_date: date) -> list[dict]:
    offset = _norway_offset(target_date)
    results = []
    for entry in timeseries:
        t = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        local_hour = (t.hour + offset) % 24
        local_date = (t + timedelta(hours=offset)).date()
        if local_date == target_date and DAYTIME_START_HOUR <= local_hour < DAYTIME_END_HOUR:
            results.append(entry)
    return results


def _extract_hour_data(entry: dict) -> dict:
    instant = entry.get("data", {}).get("instant", {}).get("details", {})
    n1 = entry.get("data", {}).get("next_1_hours", {}).get("details", {})
    n6 = entry.get("data", {}).get("next_6_hours", {}).get("details", {})

    precip = 0.0
    if "precipitation_amount" in n1:
        precip = n1["precipitation_amount"]
    elif "precipitation_amount" in n6:
        precip = n6["precipitation_amount"] / 6.0

    symbol = None
    n1s = entry.get("data", {}).get("next_1_hours", {}).get("summary", {})
    n6s = entry.get("data", {}).get("next_6_hours", {}).get("summary", {})
    if n1s.get("symbol_code"):
        symbol = n1s["symbol_code"]
    elif n6s.get("symbol_code"):
        symbol = n6s["symbol_code"]

    return {
        "temp": instant.get("air_temperature", 10.0),
        "precip": precip,
        "cloud": instant.get("cloud_area_fraction", 50.0),
        "wind": instant.get("wind_speed", 5.0),
        "uv": instant.get("ultraviolet_index_clear_sky", 0.0),
        "symbol": symbol,
    }


# --- Weather timeline: group consecutive hours with similar conditions ---

def _symbol_to_condition(symbol: str | None, cloud_pct: float) -> str:
    """Map a symbol code + cloud% to a simplified condition label."""
    if symbol is None:
        if cloud_pct < 30:
            return "sun"
        if cloud_pct < 70:
            return "partly cloudy"
        return "cloudy"
    s = symbol.lower().replace("_night", "").replace("_day", "")
    if "rain" in s or "sleet" in s or "drizzle" in s:
        if "heavy" in s:
            return "heavy rain"
        if "light" in s:
            return "light rain"
        return "rain"
    if "snow" in s:
        return "snow"
    if "thunder" in s:
        return "thunder"
    if "fog" in s:
        return "fog"
    if s in ("clearsky",):
        return "sun"
    if s in ("fair",):
        return "sun"
    if "partlycloudy" in s:
        return "partly cloudy"
    if "cloudy" in s:
        return "cloudy"
    # fallback
    if cloud_pct < 30:
        return "sun"
    if cloud_pct < 70:
        return "partly cloudy"
    return "cloudy"


CONDITION_ICONS = {
    "sun": "\u2600\ufe0f",
    "partly cloudy": "\u26c5",
    "cloudy": "\u2601\ufe0f",
    "light rain": "\U0001f326\ufe0f",
    "rain": "\U0001f327\ufe0f",
    "heavy rain": "\U0001f327\ufe0f",
    "snow": "\u2744\ufe0f",
    "thunder": "\u26a1",
    "fog": "\U0001f32b\ufe0f",
}


def _build_timeline(hours: list[dict], target_date: date) -> list[dict]:
    """Build a timeline of weather segments for display.

    Returns list of {"condition": str, "icon": str, "start": int, "end": int}
    where start/end are local hours.
    """
    if not hours:
        return []
    offset = _norway_offset(target_date)
    segments = []
    for entry in hours:
        vals = _extract_hour_data(entry)
        t = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        local_hour = (t.hour + offset) % 24
        cond = _symbol_to_condition(vals["symbol"], vals["cloud"])

        if segments and segments[-1]["condition"] == cond:
            segments[-1]["end"] = local_hour + 1
        else:
            segments.append({
                "condition": cond,
                "icon": CONDITION_ICONS.get(cond, ""),
                "start": local_hour,
                "end": local_hour + 1,
            })
    return segments


def _timeline_text(segments: list[dict]) -> str:
    """Compact text like 'cloudy (08-12) -> sun (12-16) -> rain (16-21)'."""
    parts = []
    for seg in segments:
        parts.append(f"{seg['icon']} {seg['condition']} ({seg['start']:02d}-{seg['end']:02d})")
    return " \u2192 ".join(parts)


# --- Weather summary in words ---

def _weather_summary_text(summary: dict, sea_temp: float | None, segments: list[dict],
                          sun_exposure: float = 1.0) -> str:
    """Generate a brief human-readable weather summary."""
    if not summary:
        return "No forecast available"

    parts = []
    temp_hi = summary.get("temp_high", 0)
    cloud = summary.get("cloud_pct", 50)
    precip = summary.get("precip_mm", 0)
    wind = summary.get("wind_avg", 0)

    # Sun assessment
    sun_hours = sum(s["end"] - s["start"] for s in segments if s["condition"] == "sun")
    partly_hours = sum(s["end"] - s["start"] for s in segments if s["condition"] == "partly cloudy")
    rain_hours = sum(s["end"] - s["start"] for s in segments if "rain" in s["condition"])

    # Valley shading qualifier
    shade_note = ""
    if sun_exposure <= 0.4:
        shade_note = " (valley shade)"
    elif sun_exposure <= 0.6:
        shade_note = " (limited sun reach)"

    if sun_hours >= 8:
        parts.append(f"Sunny all day{shade_note}, {temp_hi}\u00b0C")
    elif sun_hours >= 4:
        parts.append(f"Good sun spells ({sun_hours}h){shade_note}, {temp_hi}\u00b0C")
    elif partly_hours >= 6:
        parts.append(f"Partly cloudy{shade_note}, {temp_hi}\u00b0C")
    elif rain_hours >= 4:
        parts.append(f"Rainy ({precip:.0f}mm), {temp_hi}\u00b0C")
    elif precip > 5:
        parts.append(f"Wet day ({precip:.0f}mm), {temp_hi}\u00b0C")
    elif cloud > 80:
        parts.append(f"Overcast, {temp_hi}\u00b0C")
    else:
        parts.append(f"Mixed skies{shade_note}, {temp_hi}\u00b0C")

    if wind > 8:
        parts.append("windy")
    elif wind > 5:
        parts.append("some wind")

    if sea_temp is not None:
        parts.append(f"sea {sea_temp}\u00b0C")

    return ". ".join(parts[:2]) + ("" if len(parts) <= 2 else f". Sea {sea_temp}\u00b0C")


# --- Main scoring ---

def score_day(timeseries: list[dict], target_date: date, sun_exposure: float = 1.0) -> dict:
    hours = _filter_daytime_hours(timeseries, target_date)
    if not hours:
        return {"score": 0, "summary": None, "timeline": [], "timeline_text": "", "sun_exposure": sun_exposure}

    offset = _norway_offset(target_date)
    weighted_scores = []
    temps = []
    total_precip = 0.0
    wind_vals = []
    cloud_vals = []

    for entry in hours:
        vals = _extract_hour_data(entry)
        t = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        local_hour = (t.hour + offset) % 24
        weight = 1.5 if 10 <= local_hour <= 16 else 1.0

        # Sun exposure reduces the effective benefit of clear skies
        # A valley with 0.3 exposure gets only 30% of the sunshine score
        cloud_score = _score_cloud(vals["cloud"]) * sun_exposure
        uv_score = _score_uv(vals["uv"]) * sun_exposure

        hour_score = (
            _score_precip(vals["precip"])
            + _score_temp(vals["temp"])
            + cloud_score
            + _score_wind(vals["wind"])
            + uv_score
        )
        weighted_scores.append((hour_score, weight))
        temps.append(vals["temp"])
        total_precip += vals["precip"]
        wind_vals.append(vals["wind"])
        cloud_vals.append(vals["cloud"])

    total_weight = sum(w for _, w in weighted_scores)
    avg_score = sum(s * w for s, w in weighted_scores) / total_weight if total_weight else 0
    avg_wind = sum(wind_vals) / len(wind_vals) if wind_vals else 0
    avg_cloud = sum(cloud_vals) / len(cloud_vals) if cloud_vals else 50

    # Timeline
    timeline = _build_timeline(hours, target_date)
    tl_text = _timeline_text(timeline)

    # Pick dominant midday symbol
    midday_hours = [e for e in hours
                    if 10 <= (datetime.fromisoformat(e["time"].replace("Z", "+00:00")).hour + offset) % 24 <= 15]
    symbols = [_extract_hour_data(e)["symbol"] for e in (midday_hours or hours) if _extract_hour_data(e)["symbol"]]
    symbol = max(set(symbols), key=symbols.count) if symbols else "cloudy"

    summary = {
        "temp_high": round(max(temps)),
        "temp_low": round(min(temps)),
        "precip_mm": round(total_precip, 1),
        "wind_avg": round(avg_wind, 1),
        "cloud_pct": round(avg_cloud),
        "symbol": symbol,
    }

    return {
        "score": round(avg_score, 1),
        "summary": summary,
        "timeline": timeline,
        "timeline_text": tl_text,
        "sun_exposure": sun_exposure,
    }


def get_sea_temp(ocean_data: dict | None, target_date: date) -> float | None:
    if not ocean_data:
        return None
    timeseries = ocean_data.get("properties", {}).get("timeseries", [])
    for entry in timeseries:
        t = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        if t.date() == target_date:
            details = entry.get("data", {}).get("instant", {}).get("details", {})
            sea_temp = details.get("sea_water_temperature")
            if sea_temp is not None:
                return round(sea_temp, 1)
    return None


def score_destination(
    dest: dict,
    location_data: dict,
    ocean_data: dict | None,
    saturday: date,
    sunday: date,
) -> dict:
    timeseries = location_data.get("properties", {}).get("timeseries", [])
    sun_exp = dest.get("sun_exposure", 1.0)

    sat_result = score_day(timeseries, saturday, sun_exp)
    sun_result = score_day(timeseries, sunday, sun_exp)

    sat_score = sat_result["score"]
    sun_score = sun_result["score"]
    weekend_score = sat_score * SATURDAY_WEIGHT + sun_score * SUNDAY_WEIGHT

    sea_temp_sat = get_sea_temp(ocean_data, saturday)
    sea_temp_sun = get_sea_temp(ocean_data, sunday)

    # Bonuses
    bonus = 0.0
    activities = dest.get("activities", [])

    if "swimming" in activities and sat_result["summary"] and sun_result["summary"]:
        avg_temp = (sat_result["summary"]["temp_high"] + sun_result["summary"]["temp_high"]) / 2
        avg_precip = (sat_result["summary"]["precip_mm"] + sun_result["summary"]["precip_mm"]) / 2
        sea_temp = sea_temp_sat or sea_temp_sun
        if (avg_temp >= MIN_SWIM_AIR_TEMP and avg_precip < 1.0
                and (sea_temp is None or sea_temp >= MIN_SWIM_SEA_TEMP)):
            bonus += 8

    if "hiking" in activities and sat_result["summary"] and sun_result["summary"]:
        avg_temp = (sat_result["summary"]["temp_high"] + sun_result["summary"]["temp_high"]) / 2
        avg_precip = (sat_result["summary"]["precip_mm"] + sun_result["summary"]["precip_mm"]) / 2
        avg_wind = (sat_result["summary"]["wind_avg"] + sun_result["summary"]["wind_avg"]) / 2
        if 12 <= avg_temp <= 22 and avg_precip < 2.0 and avg_wind < 8:
            bonus += 5

    if sat_score >= 60 and sun_score >= 60:
        bonus += 10

    total = round(weekend_score + bonus, 1)

    # Weather summary text
    sat_summary_text = _weather_summary_text(sat_result["summary"], sea_temp_sat, sat_result["timeline"], sun_exp)
    sun_summary_text = _weather_summary_text(sun_result["summary"], sea_temp_sun, sun_result["timeline"], sun_exp)

    return {
        "dest": dest,
        "score": total,
        "sat": {
            **(sat_result["summary"] or {}),
            "score": sat_score,
            "sea_temp": sea_temp_sat,
            "timeline": sat_result["timeline"],
            "timeline_text": sat_result["timeline_text"],
            "summary_text": sat_summary_text,
        },
        "sun": {
            **(sun_result["summary"] or {}),
            "score": sun_score,
            "sea_temp": sea_temp_sun,
            "timeline": sun_result["timeline"],
            "timeline_text": sun_result["timeline_text"],
            "summary_text": sun_summary_text,
        },
    }
