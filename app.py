"""Helgetur - Weekend trip planner from Bergen."""
from __future__ import annotations

import threading

from flask import Flask, render_template, request
from datetime import datetime, date, timedelta

from planner import get_recommendations, get_upcoming_weekends, get_best_trips, get_top_windows, get_best_for_dates
from destinations import ACTIVITY_ICONS

app = Flask(__name__)


@app.route("/")
def index():
    weekend_index = request.args.get("weekend", 0, type=int)
    weekend_index = max(0, min(2, weekend_index))

    weekends = get_upcoming_weekends(count=3)

    try:
        recommendations = get_recommendations(weekend_index)
        error = None
    except Exception as e:
        recommendations = None
        error = str(e)

    return render_template(
        "index.html",
        weekends=weekends,
        selected=weekend_index,
        data=recommendations,
        error=error,
        now=datetime.now(),
        activity_icons=ACTIVITY_ICONS,
        page="weekends",
    )


@app.route("/top")
def top_picks():
    try:
        windows_2d = get_top_windows(2)
        windows_3d = get_top_windows(3)
        error = None
    except Exception as e:
        windows_2d = None
        windows_3d = None
        error = str(e)

    return render_template(
        "top.html",
        windows_2d=windows_2d,
        windows_3d=windows_3d,
        error=error,
        now=datetime.now(),
        activity_icons=ACTIVITY_ICONS,
        page="top",
    )


@app.route("/explore")
def explore():
    start_str = request.args.get("start")
    end_str = request.args.get("end")
    today = date.today()
    max_date = today + timedelta(days=8)  # 9-day forecast horizon

    trips = None
    error = None
    start_date = None
    end_date = None

    if start_str and end_str:
        try:
            start_date = date.fromisoformat(start_str)
            end_date = date.fromisoformat(end_str)
            # Clamp to forecast range
            start_date = max(start_date, today)
            end_date = min(end_date, max_date)
            if end_date < start_date:
                end_date = start_date
            trips = get_best_for_dates(start_date, end_date)
        except Exception as e:
            error = str(e)

    return render_template(
        "explore.html",
        trips=trips,
        start_date=start_date.isoformat() if start_date else "",
        end_date=end_date.isoformat() if end_date else "",
        min_date=today.isoformat(),
        max_date=max_date.isoformat(),
        error=error,
        now=datetime.now(),
        activity_icons=ACTIVITY_ICONS,
        page="explore",
    )


def prefetch_weather():
    from weather_service import fetch_all_destinations
    from destinations import DESTINATIONS
    try:
        print("Prefetching weather data for all destinations...")
        fetch_all_destinations(DESTINATIONS)
        print(f"Cache warmed for {len(DESTINATIONS)} destinations.")
    except Exception as e:
        print(f"Prefetch error: {e}")


if __name__ == "__main__":
    threading.Thread(target=prefetch_weather, daemon=True).start()
    app.run(debug=True, port=5000)
