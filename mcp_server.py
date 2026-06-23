import asyncio
import json
import os
import sys
import math
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from dotenv import load_dotenv
import websockets
from mcp.server.fastmcp import FastMCP

# Load environment variables from the .env file
load_dotenv()

# Global vessel cache: mmsi (int) -> vessel data (dict)
vessels: dict[int, dict] = {}

# Fallback mode state
fallback_mode: bool = False
fallback_timestamp: str = ""
last_message_time: float = 0.0

FALLBACK_TIMEOUT_SECONDS = 60  # Switch to fallback after 60s without messages

def log_info(message: str):
    print(f"[INFO] {message}", file=sys.stderr, flush=True)

def log_error(message: str):
    print(f"[ERROR] {message}", file=sys.stderr, flush=True)

def get_nav_status_name(status_code) -> str:
    if isinstance(status_code, str):
        if not status_code.isdigit():
            return status_code
        try:
            status_code = int(status_code)
        except ValueError:
            return status_code

    status_map = {
        0: "Under way using engine",
        1: "At anchor",
        2: "Not under command",
        3: "Restricted manoeuvrability",
        4: "Constrained by her draught",
        5: "Moored",
        6: "Aground",
        7: "Engaged in fishing",
        8: "Under way sailing",
        15: "Undefined"
    }
    return status_map.get(status_code, f"Status {status_code}")

def get_bounding_box(lat: float, lon: float, radius_km: float) -> list[list[list[float]]]:
    delta_lat = radius_km / 111.0
    lat_rad = math.radians(lat)
    delta_lon = radius_km / (111.0 * math.cos(lat_rad))

    min_lat = lat - delta_lat
    max_lat = lat + delta_lat
    min_lon = lon - delta_lon
    max_lon = lon + delta_lon

    return [[[min_lat, min_lon], [max_lat, max_lon]]]

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2)**2
    c = 2 * math.asin(math.sqrt(a))
    return r * c

def load_fallback_vessels():
    """Load fallback vessels from fallback_vessels.json."""
    global vessels, fallback_mode, fallback_timestamp

    fallback_path = os.path.join(os.path.dirname(__file__), "fallback_vessels.json")
    if not os.path.exists(fallback_path):
        log_error("Fallback failed: fallback_vessels.json not found.")
        return

    try:
        with open(fallback_path, "r") as f:
            fallback_list = json.load(f)

        vessels.clear()
        for v in fallback_list:
            mmsi = v.get("mmsi")
            if mmsi:
                vessels[mmsi] = v

        fallback_timestamp = "2026-06-21T10:25:39+00:00"
        fallback_mode = True
        log_info(f"[FALLBACK] Loaded {len(vessels)} vessels from fallback_vessels.json")
        write_fallback_state(True, fallback_timestamp)

    except Exception as e:
        log_error(f"Fallback load error: {e}")

def write_fallback_state(active: bool, timestamp: str = ""):
    """Write fallback state to disk so server.py can read it."""
    state_path = os.path.join(os.path.dirname(__file__), "reports", "fallback_state.json")
    try:
        with open(state_path, "w") as f:
            json.dump({
                "fallback_mode": active,
                "fallback_timestamp": timestamp
            }, f)
    except Exception as e:
        log_error(f"Could not write fallback_state.json: {e}")

def process_message(message: dict):
    """Parse incoming AISstream messages and update the global vessel cache."""
    global last_message_time, fallback_mode

    msg_type = message.get("MessageType")
    if not msg_type:
        return

    # We are receiving live data — exit fallback mode
    if fallback_mode:
        log_info("[LIVE] AISstream feed restored. Switching back to live mode.")
        fallback_mode = False
        vessels.clear()
        write_fallback_state(False)

    last_message_time = asyncio.get_event_loop().time()

    meta = message.get("MetaData", {})
    mmsi = None
    if "MMSI" in meta:
        try:
            mmsi = int(meta["MMSI"])
        except ValueError:
            pass

    inner_msg = message.get("Message", {}).get(msg_type, {})
    if mmsi is None:
        mmsi_val = inner_msg.get("UserID") or inner_msg.get("MMSI")
        if mmsi_val is not None:
            try:
                mmsi = int(mmsi_val)
            except ValueError:
                pass

    if mmsi is None:
        return

    if mmsi not in vessels:
        vessels[mmsi] = {
            "mmsi": mmsi,
            "name": "",
            "latitude": 0.0,
            "longitude": 0.0,
            "speed_knots": 0.0,
            "course": 0.0,
            "heading": 511,
            "nav_status": "Unknown",
            "last_updated": ""
        }

    name_val = inner_msg.get("Name") or inner_msg.get("VesselName") or inner_msg.get("ShipName")
    if name_val:
        vessels[mmsi]["name"] = str(name_val).strip()

    if msg_type in ("PositionReport", "StandardClassBPositionReport", "ExtendedClassBPositionReport"):
        vessels[mmsi]["latitude"] = inner_msg.get("Latitude", vessels[mmsi]["latitude"])
        vessels[mmsi]["longitude"] = inner_msg.get("Longitude", vessels[mmsi]["longitude"])
        vessels[mmsi]["speed_knots"] = inner_msg.get("Sog", vessels[mmsi]["speed_knots"])
        vessels[mmsi]["course"] = inner_msg.get("Cog", vessels[mmsi]["course"])
        vessels[mmsi]["heading"] = inner_msg.get("TrueHeading", vessels[mmsi]["heading"])

        nav_status_raw = inner_msg.get("NavigationalStatus")
        if nav_status_raw is not None:
            vessels[mmsi]["nav_status"] = get_nav_status_name(nav_status_raw)

        vessels[mmsi]["last_updated"] = datetime.now(timezone.utc).isoformat()

    elif msg_type == "ShipStaticData":
        vessels[mmsi]["last_updated"] = datetime.now(timezone.utc).isoformat()

async def monitor_fallback():
    """Watch for AISstream silence and activate fallback if needed."""
    global last_message_time, fallback_mode

    await asyncio.sleep(FALLBACK_TIMEOUT_SECONDS)  # Give the stream time to warm up

    while True:
        await asyncio.sleep(10)
        if fallback_mode:
            continue

        now = asyncio.get_event_loop().time()
        elapsed = now - last_message_time if last_message_time > 0 else FALLBACK_TIMEOUT_SECONDS + 1

        if elapsed > FALLBACK_TIMEOUT_SECONDS:
            log_info(f"[FALLBACK] No AIS messages for {int(elapsed)}s. Activating fallback mode...")
            load_fallback_vessels()

async def run_ais_stream_background(api_key: str, bounding_boxes: list):
    """Run connection loop to AISstream.io websocket in the background."""
    global last_message_time

    uri = "wss://stream.aisstream.io/v0/stream"
    subscribe_message = {
        "APIKey": api_key,
        "BoundingBoxes": bounding_boxes
    }

    last_message_time = asyncio.get_event_loop().time()  # Init timer at startup

    while True:
        try:
            log_info(f"Connecting to AISstream.io at {uri}...")
            async with websockets.connect(uri) as websocket:
                log_info("Connected! Sending subscription request...")
                await websocket.send(json.dumps(subscribe_message))
                log_info("Subscription sent. Listening for messages...")

                async for message_str in websocket:
                    try:
                        message = json.loads(message_str)
                        process_message(message)
                    except json.JSONDecodeError:
                        log_error("Failed to decode JSON message from stream")
                    except Exception as e:
                        log_error(f"Error processing message: {e}")

        except asyncio.CancelledError:
            log_info("Background AISstream task cancelled.")
            break
        except Exception as e:
            log_error(f"Connection error or lost: {e}. Reconnecting in 5 seconds...")
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                log_info("Background AISstream task cancelled during sleep.")
                break

@asynccontextmanager
async def server_lifespan(server: FastMCP):
    api_key = os.getenv("AISSTREAM_API_KEY")
    if not api_key:
        log_error("AISSTREAM_API_KEY not found in environment variables!")

    port_lat = float(os.getenv("PORT_LAT", "41.35"))
    port_lon = float(os.getenv("PORT_LON", "2.175"))
    port_radius_km = float(os.getenv("PORT_RADIUS_KM", "7.0"))

    bounding_boxes = get_bounding_box(port_lat, port_lon, port_radius_km)
    log_info(f"Starting server with port center: ({port_lat}, {port_lon}), radius: {port_radius_km} km")
    log_info(f"Calculated Bounding Box: {bounding_boxes}")

    bg_task = None
    fallback_task = None

    if api_key:
        bg_task = asyncio.create_task(run_ais_stream_background(api_key, bounding_boxes))
        fallback_task = asyncio.create_task(monitor_fallback())
    else:
        log_error("Skipping background task creation due to missing API key.")

    try:
        yield {}
    finally:
        for task in [bg_task, fallback_task]:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        log_info("Background tasks stopped successfully.")

# Create the FastMCP server instance
mcp = FastMCP("port-watch-mcp", lifespan=server_lifespan)

@mcp.tool()
async def get_vessels_in_area(lat: float, lon: float, radius_km: float) -> str:
    """Get a list of vessels currently within the specified radius of a geographic coordinate."""
    results = []
    for mmsi, vessel in vessels.items():
        if vessel["latitude"] == 0.0 and vessel["longitude"] == 0.0:
            continue

        dist = haversine_distance(lat, lon, vessel["latitude"], vessel["longitude"])
        if dist <= radius_km:
            v_copy = vessel.copy()
            v_copy["distance_km"] = round(dist, 3)
            results.append(v_copy)

    results.sort(key=lambda x: x["distance_km"])
    return json.dumps(results, indent=2)

@mcp.tool()
async def get_port_traffic_summary(lat: float, lon: float, radius_km: float) -> str:
    """Get counts of total, moving, and anchored/moored vessels within the specified radius."""
    total_vessels = 0
    moving_vessels = 0
    anchored_vessels = 0

    for mmsi, vessel in vessels.items():
        if vessel["latitude"] == 0.0 and vessel["longitude"] == 0.0:
            continue

        dist = haversine_distance(lat, lon, vessel["latitude"], vessel["longitude"])
        if dist <= radius_km:
            total_vessels += 1

            nav_status = vessel.get("nav_status", "").lower()
            speed = vessel.get("speed_knots", 0.0)

            if "anchor" in nav_status or "moored" in nav_status:
                anchored_vessels += 1
            elif nav_status in ("unknown", "undefined", "") and speed <= 0.5:
                anchored_vessels += 1
            elif speed > 0.5:
                moving_vessels += 1
            else:
                anchored_vessels += 1

    summary = {
        "total_vessels": total_vessels,
        "moving_vessels": moving_vessels,
        "anchored_vessels": anchored_vessels,
        "anchored_ratio": round(anchored_vessels / total_vessels, 4) if total_vessels > 0 else 0.0,
        "fallback_mode": fallback_mode,
        "fallback_timestamp": fallback_timestamp if fallback_mode else None,
        "radius_km": radius_km,
        "center": {"lat": lat, "lon": lon}
    }
    return json.dumps(summary, indent=2)

if __name__ == "__main__":
    mcp.run()
