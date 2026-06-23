"""
Reporter Agent for the Port Watch system.

Built with Google ADK. Uses an LlmAgent (powered by Gemini) with two tools:
- get_current_port_status: queries the MCP server for live traffic data
  and computes the congestion status (reusing the Analyst Agent's logic).
- get_congestion_trend: runs the linear regression trend projection
  (reusing the Predictor Agent's logic).

The agent follows the instructions in .agent/skills/port-report-writer/SKILL.md
to compose a plain-English executive report, then saves it to reports/.
"""

import json
import os
import statistics
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from google.adk.models import Gemini
from google.adk.runners import InMemoryRunner
from google.genai import types

# Reuse the same MCP client + analysis helpers as the other agents.
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

load_dotenv()

SCRIPT_DIR = Path(__file__).parent
HISTORY_FILE = SCRIPT_DIR / "traffic_history.json"
REPORTS_DIR = SCRIPT_DIR / "reports"
MCP_SERVER_PATH = SCRIPT_DIR / "mcp_server.py"

PORT_LAT = float(os.getenv("PORT_LAT", "41.35"))
PORT_LON = float(os.getenv("PORT_LON", "2.175"))
PORT_RADIUS_KM = float(os.getenv("PORT_RADIUS_KM", "7.0"))
PREDICTION_WINDOW_SAMPLES = int(os.getenv("PREDICTION_WINDOW_SAMPLES", "10"))
TREND_STABILITY_THRESHOLD = float(os.getenv("TREND_STABILITY_THRESHOLD", "0.00001"))


def _load_history() -> list[dict]:
    """Load the persistent traffic history written by the Analyst Agent."""
    if not HISTORY_FILE.exists():
        return []
    try:
        with open(HISTORY_FILE, "r") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, IOError):
        return []


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    return statistics.median(values)


async def get_current_port_status(lat: float = PORT_LAT, lon: float = PORT_LON, radius_km: float = PORT_RADIUS_KM) -> str:
    """Get the live port traffic snapshot, congestion status, and individual vessel list."""
    import asyncio
    import math

    # ── Check fallback state ───────────────────────────────────────────────
    fallback_state_path = SCRIPT_DIR / "reports" / "fallback_state.json"
    fallback_vessels_path = SCRIPT_DIR / "fallback_vessels.json"
    fallback_mode = False
    fallback_timestamp = ""

    if fallback_state_path.exists():
        try:
            with open(fallback_state_path, "r") as f:
                state = json.load(f)
            if state.get("fallback_mode") and fallback_vessels_path.exists():
                fallback_mode = True
                fallback_timestamp = state.get("fallback_timestamp", "")
        except Exception:
            pass

    if fallback_mode:
        print("[Port Watch] Fallback mode active — loading cached vessel data...")
        with open(fallback_vessels_path, "r") as f:
            fallback_list = json.load(f)

        def haversine(lat1, lon1, lat2, lon2):
            r = 6371.0
            phi1, phi2 = math.radians(lat1), math.radians(lat2)
            dphi = math.radians(lat2 - lat1)
            dlam = math.radians(lon2 - lon1)
            a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlam/2)**2
            return r * 2 * math.asin(math.sqrt(a))

        vessels_raw = []
        for v in fallback_list:
            dist = haversine(lat, lon, v["latitude"], v["longitude"])
            if dist <= radius_km:
                v_copy = v.copy()
                v_copy["distance_km"] = round(dist, 3)
                vessels_raw.append(v_copy)

        total = len(vessels_raw)
        anchored = sum(
            1 for v in vessels_raw
            if "anchor" in v.get("nav_status", "").lower()
            or "moored" in v.get("nav_status", "").lower()
            or v.get("speed_knots", 0) <= 0.5
        )
        moving = total - anchored

    else:
        # ── Live mode: connect to MCP subprocess ──────────────────────────
        server_params = StdioServerParameters(
            command="python", args=[str(MCP_SERVER_PATH)]
        )
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await asyncio.sleep(30)
                result_summary = await session.call_tool(
                    "get_port_traffic_summary",
                    {"lat": lat, "lon": lon, "radius_km": radius_km},
                )
                summary = json.loads(result_summary.content[0].text)

                result_vessels = await session.call_tool(
                    "get_vessels_in_area",
                    {"lat": lat, "lon": lon, "radius_km": radius_km},
                )
                vessels_raw = json.loads(result_vessels.content[0].text)

        total = summary.get("total_vessels", 0)
        anchored = summary.get("anchored_vessels", 0)
        moving = summary.get("moving_vessels", 0)

    current_ratio = anchored / total if total > 0 else 0.0

    history = _load_history()
    all_ratios = [s["anchored_ratio"] for s in history if "anchored_ratio" in s]
    baseline = _median(all_ratios) if all_ratios else current_ratio
    delta_pct = ((current_ratio - baseline) / baseline * 100) if baseline > 0 else 0.0

    if delta_pct > 60:
        status = "high_congestion"
    elif delta_pct > 30:
        status = "elevated_congestion"
    else:
        status = "normal"

    sample = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "total_vessels": total,
        "moving_vessels": moving,
        "anchored_vessels": anchored,
        "anchored_ratio": round(current_ratio, 4),
    }
    history.append(sample)
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2)

    vessels_for_map = []
    for v in vessels_raw:
        speed = v.get("speed_knots", 0)
        vessels_for_map.append({
            "mmsi": v.get("mmsi"),
            "name": v.get("name", ""),
            "lat": v.get("latitude"),
            "lon": v.get("longitude"),
            "speed_knots": speed,
            "course": v.get("course", 0),
            "heading": v.get("heading", 511),
            "nav_status": v.get("nav_status", "Unknown"),
            "distance_km": v.get("distance_km"),
            "last_updated": v.get("last_updated", ""),
            "moving": speed > 0.5,
        })

    return json.dumps({
        "total_vessels": total,
        "moving_vessels": moving,
        "anchored_vessels": anchored,
        "anchored_ratio": round(current_ratio, 4),
        "median_baseline": round(baseline, 4),
        "delta_pct": round(delta_pct, 2),
        "congestion_status": status,
        "timestamp": sample["timestamp"],
        "fallback_mode": fallback_mode,
        "fallback_timestamp": fallback_timestamp,
        "vessels": vessels_for_map,
    })


def get_congestion_trend() -> str:
    """Get the projected congestion trend using linear regression on recent history.

    Reads traffic_history.json, fits a simple linear trend on the last N
    samples, and projects time-to-threshold if the trend is increasing.
    Returns a JSON string with the trend direction, slope, and projection.
    """
    history = _load_history()
    if len(history) < 3:
        return json.dumps({
            "error": "Insufficient data: need at least 3 samples to perform trend prediction."
        })

    window = history[-PREDICTION_WINDOW_SAMPLES:]
    timestamps = [datetime.fromisoformat(s["timestamp"]).timestamp() for s in window]
    ratios = [s["anchored_ratio"] for s in window]

    t0 = timestamps[0]
    x = [t - t0 for t in timestamps]
    y = ratios
    n = len(window)

    sum_x, sum_y = sum(x), sum(y)
    sum_xx = sum(xi * xi for xi in x)
    sum_xy = sum(xi * yi for xi, yi in zip(x, y))
    denom = n * sum_xx - sum_x * sum_x
    m = 0.0 if denom == 0 else (n * sum_xy - sum_x * sum_y) / denom

    if m >= TREND_STABILITY_THRESHOLD:
        direction = "increasing"
    elif m <= -TREND_STABILITY_THRESHOLD:
        direction = "decreasing"
    else:
        direction = "stable"

    all_ratios = [s["anchored_ratio"] for s in history]
    baseline = _median(all_ratios)
    current_ratio = ratios[-1]
    target_elevated = baseline * 1.30
    target_high = baseline * 1.60

    result = {
        "samples_analyzed": n,
        "trend_direction": direction,
        "slope_per_hour": round(m * 3600, 6),
        "current_ratio": round(current_ratio, 4),
        "median_baseline": round(baseline, 4),
    }

    if direction == "increasing":
        minutes_to_elevated = 0.0 if current_ratio >= target_elevated else (target_elevated - current_ratio) / (m * 60)
        minutes_to_high = 0.0 if current_ratio >= target_high else (target_high - current_ratio) / (m * 60)
        result["minutes_to_elevated"] = round(minutes_to_elevated, 2)
        result["minutes_to_high"] = round(minutes_to_high, 2)
    else:
        result["projection"] = "No congestion escalation is projected under current stable/decreasing trend."

    return json.dumps(result)


SKILL_PATH = SCRIPT_DIR / ".agent" / "skills" / "port-report-writer" / "SKILL.md"


def _load_skill_instructions() -> str:
    if SKILL_PATH.exists():
        return SKILL_PATH.read_text(encoding="utf-8")
    return ""


def build_reporter_agent() -> LlmAgent:
    """Construct the Reporter LlmAgent, wired with the two tools above."""
    skill_text = _load_skill_instructions()
    instruction = (
        "You are the Port Watch reporting agent. Follow the procedure and "
        "report structure defined in this skill exactly:\n\n"
        f"{skill_text}\n\n"
        "Always call get_current_port_status first, then get_congestion_trend, "
        "before writing the report. Write the final report in plain English, "
        "following the four-section structure from the skill."
    )
    return LlmAgent(
        name="port_reporter_agent",
        model=Gemini(model="gemini-2.5-flash-lite"),
        instruction=instruction,
        tools=[get_current_port_status, get_congestion_trend],
    )


async def generate_report(port_name: str = "Barcelona") -> str:
    """Run the reporter agent end-to-end and return the report text.
    
    Strategy: fetch data directly first (for the dashboard JSON), then
    pass that data as context to the LLM agent so it can write the report.
    This avoids relying on capturing tool events from the ADK runner.
    """
    import asyncio

    # Step 1: Fetch data directly — reliable, structured, for the dashboard JSON
    print("[Port Watch] Fetching live port data...")
    status_json = await get_current_port_status(PORT_LAT, PORT_LON, PORT_RADIUS_KM)
    status_data = json.loads(status_json)

    trend_json = get_congestion_trend()
    trend_data = json.loads(trend_json)

    # Step 2: Build the agent with data pre-loaded as context
    agent = build_reporter_agent()
    runner = InMemoryRunner(agent=agent, app_name="port_watch_reporter")
    session = await runner.session_service.create_session(
        app_name="port_watch_reporter", user_id="operator"
    )

    # Pass the already-fetched data directly in the prompt so the agent
    # doesn't need to call the tools again — faster and more reliable.
    query = (
        f"Generate today's port traffic report for {port_name}. "
        f"Use this live data (already fetched):\n\n"
        f"PORT STATUS:\n{status_json}\n\n"
        f"CONGESTION TREND:\n{trend_json}\n\n"
        f"Write the four-section report following the skill instructions exactly."
    )

    msg = types.Content(role="user", parts=[types.Part(text=query)])

    report_chunks = []
    async for event in runner.run_async(
        user_id="operator", session_id=session.id, new_message=msg
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                if part.text:
                    report_chunks.append(part.text)

    report_text = "".join(report_chunks)

    # Step 3: Save outputs
    REPORTS_DIR.mkdir(exist_ok=True)
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Save markdown report
    report_path = REPORTS_DIR / f"port-report-{date_str}.md"
    report_path.write_text(report_text, encoding="utf-8")

    # Save latest_data.json for the dashboard — now with real data
    dashboard_data = {
        "port_name": port_name,
        "timestamp": status_data.get("timestamp", datetime.now(timezone.utc).isoformat()),
        "congestion_status": status_data.get("congestion_status", "normal"),
        "total_vessels": status_data.get("total_vessels", 0),
        "moving_vessels": status_data.get("moving_vessels", 0),
        "anchored_vessels": status_data.get("anchored_vessels", 0),
        "anchored_ratio": status_data.get("anchored_ratio", 0),
        "median_baseline": status_data.get("median_baseline", 0),
        "delta_pct": status_data.get("delta_pct", 0),
        "trend_direction": trend_data.get("trend_direction", "stable"),
        "slope_per_hour": trend_data.get("slope_per_hour", 0),
        "minutes_to_elevated": trend_data.get("minutes_to_elevated"),
        "minutes_to_high": trend_data.get("minutes_to_high"),
        "projection": trend_data.get("projection", ""),
        "vessels": status_data.get("vessels", []),
        "fallback_mode": status_data.get("fallback_mode", False),
        "fallback_timestamp": status_data.get("fallback_timestamp", ""),
        "summary": report_text,
    }

    data_path = REPORTS_DIR / "latest_data.json"
    data_path.write_text(json.dumps(dashboard_data, indent=2), encoding="utf-8")
    print(f"[Port Watch] Dashboard data saved to {data_path}")

    return report_text


if __name__ == "__main__":
    import asyncio
    import sys

    port = sys.argv[1] if len(sys.argv) > 1 else "Barcelona"
    final_report = asyncio.run(generate_report(port))
    print(final_report)
