"""Fetch and cache weather data from MET Norway APIs."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

from config import (
    CACHE_TTL_SECONDS,
    LOCATION_FORECAST_URL,
    OCEAN_FORECAST_URL,
    USER_AGENT,
)

CACHE_DIR = Path(__file__).parent / "cache"
HEADERS = {"User-Agent": USER_AGENT}

# Rate limiter: max 10 actual API calls per second (generous for MET)
_api_lock = threading.Lock()
_last_api_call = 0.0
_MIN_API_INTERVAL = 0.1  # 100ms between actual API calls


def _rate_limit():
    """Sleep if needed to respect rate limiting. Only called on cache misses."""
    global _last_api_call
    with _api_lock:
        now = time.time()
        elapsed = now - _last_api_call
        if elapsed < _MIN_API_INTERVAL:
            time.sleep(_MIN_API_INTERVAL - elapsed)
        _last_api_call = time.time()


def _cache_path(prefix: str, lat: float, lon: float) -> Path:
    return CACHE_DIR / f"{prefix}_{lat:.2f}_{lon:.2f}.json"


def _is_cache_valid(path: Path) -> bool:
    if not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < CACHE_TTL_SECONDS


def _read_cache(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_cache(path: Path, data):
    CACHE_DIR.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def fetch_location_forecast(lat: float, lon: float, altitude: int | None = None) -> dict:
    cache_file = _cache_path("location", lat, lon)
    if _is_cache_valid(cache_file):
        return _read_cache(cache_file)

    _rate_limit()
    params = {"lat": round(lat, 4), "lon": round(lon, 4)}
    if altitude is not None:
        params["altitude"] = int(altitude)

    resp = requests.get(
        LOCATION_FORECAST_URL, params=params, headers=HEADERS, timeout=10
    )
    resp.raise_for_status()
    data = resp.json()
    _write_cache(cache_file, data)
    return data


def fetch_ocean_forecast(lat: float, lon: float) -> dict | None:
    cache_file = _cache_path("ocean", lat, lon)
    if _is_cache_valid(cache_file):
        cached = _read_cache(cache_file)
        return cached

    _rate_limit()
    params = {"lat": round(lat, 4), "lon": round(lon, 4)}
    resp = requests.get(
        OCEAN_FORECAST_URL, params=params, headers=HEADERS, timeout=10
    )
    if resp.status_code == 422:
        _write_cache(cache_file, None)
        return None
    resp.raise_for_status()
    data = resp.json()
    _write_cache(cache_file, data)
    return data


def _fetch_one(dest: dict) -> tuple[str, dict | None]:
    """Fetch weather for a single destination. Returns (dest_id, result_dict)."""
    try:
        loc_data = fetch_location_forecast(
            dest["lat"], dest["lon"], dest.get("altitude")
        )
    except Exception as e:
        print(f"Warning: failed to fetch forecast for {dest['id']}: {e}")
        return dest["id"], None

    ocean_data = None
    if dest.get("coastal") and dest.get("ocean_lat"):
        try:
            ocean_data = fetch_ocean_forecast(
                dest["ocean_lat"], dest["ocean_lon"]
            )
        except Exception as e:
            print(f"Warning: failed to fetch ocean data for {dest['id']}: {e}")

    return dest["id"], {"location": loc_data, "ocean": ocean_data}


def fetch_all_destinations(destinations: list[dict]) -> dict:
    """Fetch weather for all destinations in parallel. Returns {dest_id: {location, ocean}}.

    Cache hits return instantly (no rate limiting).
    Actual API calls are rate-limited to 100ms apart.
    Uses up to 8 threads for parallel fetching.
    """
    results = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(_fetch_one, dest): dest for dest in destinations}
        for future in as_completed(futures):
            dest_id, data = future.result()
            if data is not None:
                results[dest_id] = data
    return results
