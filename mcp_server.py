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

def log_info(message: str):
    """Log information message to stderr so it does not interfere with MCP stdout."""
    print(f"[INFO] {message}", file=sys.stderr, flush=True)

def log_error(message: str):
    """Log error message to stderr so it does not interfere with MCP stdout."""
    print(f"[ERROR] {message}", file=sys.stderr, flush=True)

def get_nav_status_name(status_code) -> str:
    """Map AIS numerical navigational status codes to human-readable strings."""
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
    """Calculate bounding box coordinates from a center lat/lon and circular radius."""
    # 1 degree of latitude is approximately 111 km
    delta_lat = radius_km / 111.0
    
    # 1 degree of longitude is approximately 111 * cos(latitude) km
    lat_rad = math.radians(lat)
    delta_lon = radius_km / (111.0 * math.cos(lat_rad))
    
    min_lat = lat - delta_lat
    max_lat = lat + delta_lat
    min_lon = lon - delta_lon
    max_lon = lon + delta_lon
    
    # AISstream format: [[[min_lat, min_lon], [max_lat, max_lon]]]
    return [[[min_lat, min_lon], [max_lat, max_lon]]]

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great-circle distance between two points on the Earth in kilometers."""
    r = 6371.0  # Earth's radius in km
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    
    a = math.sin(delta_phi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2)**2
    c = 2 * math.asin(math.sqrt(a))
    return r * c

def process_message(message: dict):
    """Parse incoming AISstream messages and update the global vessel cache."""
    msg_type = message.get("MessageType")
    if not msg_type:
        return
        
    meta = message.get("MetaData", {})
    mmsi = None
    if "MMSI" in meta:
        try:
            mmsi = int(meta["MMSI"])
        except ValueError:
            pass
            
    inner_msg = message.get("Message", {}).get(msg_type, {})
    if mmsi is None:
        # Fallback to inner message fields
        mmsi_val = inner_msg.get("UserID") or inner_msg.get("MMSI")
        if mmsi_val is not None:
            try:
                mmsi = int(mmsi_val)
            except ValueError:
                pass
                
    if mmsi is None:
        return
        
    # Initialize vessel entry if not already present
    if mmsi not in vessels:
        vessels[mmsi] = {
            "mmsi": mmsi,
            "name": "",
            "latitude": 0.0,
            "longitude": 0.0,
            "speed_knots": 0.0,
            "course": 0.0,
            "heading": 511,  # 511 indicates "not available" in AIS
            "nav_status": "Unknown",
            "last_updated": ""
        }
        
    # Update vessel name if available
    name_val = inner_msg.get("Name") or inner_msg.get("VesselName") or inner_msg.get("ShipName")
    if name_val:
        vessels[mmsi]["name"] = str(name_val).strip()
        
    # Parse position and dynamic fields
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

async def run_ais_stream_background(api_key: str, bounding_boxes: list):
    """Run connection loop to AISstream.io websocket in the background."""
    uri = "wss://stream.aisstream.io/v0/stream"
    subscribe_message = {
        "APIKey": api_key,
        "BoundingBoxes": bounding_boxes
    }
    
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
    """Manage server startup and shutdown lifecycles."""
    api_key = os.getenv("AISSTREAM_API_KEY")
    if not api_key:
        log_error("AISSTREAM_API_KEY not found in environment variables!")
        
    # Read port configurations with defaults for Port of Barcelona
    port_lat = float(os.getenv("PORT_LAT", "41.35"))
    port_lon = float(os.getenv("PORT_LON", "2.175"))
    port_radius_km = float(os.getenv("PORT_RADIUS_KM", "7.0"))
    
    bounding_boxes = get_bounding_box(port_lat, port_lon, port_radius_km)
    log_info(f"Starting server with port center: ({port_lat}, {port_lon}), radius: {port_radius_km} km")
    log_info(f"Calculated Bounding Box: {bounding_boxes}")
    
    bg_task = None
    if api_key:
        bg_task = asyncio.create_task(run_ais_stream_background(api_key, bounding_boxes))
    else:
        log_error("Skipping background task creation due to missing API key.")
        
    try:
        yield {}
    finally:
        if bg_task:
            log_info("Stopping background AISstream task...")
            bg_task.cancel()
            try:
                await bg_task
            except asyncio.CancelledError:
                pass
            log_info("Background task stopped successfully.")

# Create the FastMCP server instance
mcp = FastMCP("port-watch-mcp", lifespan=server_lifespan)

@mcp.tool()
async def get_vessels_in_area(lat: float, lon: float, radius_km: float) -> str:
    """Get a list of vessels currently within the specified radius of a geographic coordinate.
    
    Parameters:
    - lat: Latitude of center (decimal degrees)
    - lon: Longitude of center (decimal degrees)
    - radius_km: Search radius in kilometers
    """
    results = []
    for mmsi, vessel in vessels.items():
        # Check vessels with valid coordinates (not 0.0, 0.0 defaults)
        if vessel["latitude"] == 0.0 and vessel["longitude"] == 0.0:
            continue
            
        dist = haversine_distance(lat, lon, vessel["latitude"], vessel["longitude"])
        if dist <= radius_km:
            v_copy = vessel.copy()
            v_copy["distance_km"] = round(dist, 3)
            results.append(v_copy)
            
    # Sort results by distance from center point
    results.sort(key=lambda x: x["distance_km"])
    return json.dumps(results, indent=2)

@mcp.tool()
async def get_port_traffic_summary(lat: float, lon: float, radius_km: float) -> str:
    """Get counts of total, moving, and anchored/moored vessels within the specified radius.
    
    Parameters:
    - lat: Latitude of center (decimal degrees)
    - lon: Longitude of center (decimal degrees)
    - radius_km: Search radius in kilometers
    """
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
            
            # Anchored classification: explicitly anchored/moored, 
            # or if unknown/undefined, speed <= 0.5 knots
            if "anchor" in nav_status or "moored" in nav_status:
                anchored_vessels += 1
            elif nav_status in ("unknown", "undefined", "") and speed <= 0.5:
                anchored_vessels += 1
            elif speed > 0.5:
                moving_vessels += 1
            else:
                # Default case for stationary status (e.g. aground) but not moving
                anchored_vessels += 1
                
    summary = {
        "total_vessels": total_vessels,
        "moving_vessels": moving_vessels,
        "anchored_vessels": anchored_vessels,
        "radius_km": radius_km,
        "center": {
            "lat": lat,
            "lon": lon
        }
    }
    return json.dumps(summary, indent=2)

if __name__ == "__main__":
    mcp.run()
