"""
Port Watch Agent - Flask API Server

Bridges the HTML dashboard with the Python reporter agent.
Run with: python server.py
Then open: http://localhost:5000
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

# Add the project directory to the path so we can import reporter_agent
SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

from reporter_agent import generate_report

app = Flask(__name__, static_folder=str(SCRIPT_DIR))
CORS(app)

REPORTS_DIR = SCRIPT_DIR / "reports"


@app.route("/")
def index():
    """Serve the dashboard HTML."""
    return send_from_directory(str(SCRIPT_DIR), "dashboard.html")


@app.route("/reports/<path:filename>")
def serve_report(filename):
    """Serve files from the reports/ folder (latest_data.json, markdown reports)."""
    return send_from_directory(str(REPORTS_DIR), filename)


@app.route("/generate", methods=["POST"])
def generate():
    """
    Generate a new port report.
    
    Expects JSON body:
    {
        "port_name": "Barcelona",
        "lat": 41.35,
        "lon": 2.175,
        "radius_km": 7.0
    }
    
    Updates PORT_LAT, PORT_LON, PORT_RADIUS_KM env vars before running,
    then restores them after, so the reporter uses the requested coordinates.
    """
    data = request.get_json() or {}
    port_name  = data.get("port_name", "Barcelona")
    lat        = str(data.get("lat",       41.35))
    lon        = str(data.get("lon",       2.175))
    radius_km  = str(data.get("radius_km", 7.0))

    # Temporarily override env vars so reporter_agent uses the right coords
    old_lat    = os.environ.get("PORT_LAT")
    old_lon    = os.environ.get("PORT_LON")
    old_radius = os.environ.get("PORT_RADIUS_KM")

    os.environ["PORT_LAT"]       = lat
    os.environ["PORT_LON"]       = lon
    os.environ["PORT_RADIUS_KM"] = radius_km

    try:
        # reporter_agent.generate_report is async — run it in a new event loop
        asyncio.run(generate_report(port_name))

        # Read back the freshly written latest_data.json
        data_path = REPORTS_DIR / "latest_data.json"
        with open(data_path, "r") as f:
            result = json.load(f)

        return jsonify({"status": "ok", "data": result})

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

    finally:
        # Always restore original env vars
        if old_lat    is not None: os.environ["PORT_LAT"]       = old_lat
        else: os.environ.pop("PORT_LAT", None)
        if old_lon    is not None: os.environ["PORT_LON"]       = old_lon
        else: os.environ.pop("PORT_LON", None)
        if old_radius is not None: os.environ["PORT_RADIUS_KM"] = old_radius
        else: os.environ.pop("PORT_RADIUS_KM", None)


@app.route("/status")
def status():
    """Health check — returns the current latest_data.json plus fallback state."""
    data_path = REPORTS_DIR / "latest_data.json"
    fallback_path = REPORTS_DIR / "fallback_state.json"

    if data_path.exists():
        with open(data_path, "r") as f:
            result = json.load(f)

        if fallback_path.exists():
            with open(fallback_path, "r") as f:
                fallback = json.load(f)
            result["fallback_mode"] = fallback.get("fallback_mode", False)
            result["fallback_timestamp"] = fallback.get("fallback_timestamp", "")
        else:
            result["fallback_mode"] = False
            result["fallback_timestamp"] = ""

        return jsonify(result)

    return jsonify({"status": "no data yet — run /generate first"}), 404


if __name__ == "__main__":
    print("=" * 50)
    print("  Port Watch Agent — API Server")
    print("  Dashboard: http://localhost:5000")
    print("=" * 50)
    app.run(debug=False, port=5000)
