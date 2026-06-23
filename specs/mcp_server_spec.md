# MCP Server Specification: Port Watch Agent (`port-watch-mcp`)

This document outlines the design and specification for the `port-watch-mcp` Model Context Protocol (MCP) server. The server runs as a Python application, maintaining a real-time cache of vessel positions near monitored ports using the AISstream.io websocket API, and exposing tools to query this data.

## Server Details
- **Server Name**: `port-watch-mcp`
- **Implementation Language**: Python 3.10+
- **Primary SDK**: Python MCP SDK (`mcp`)

---

## Architecture Overview

The server operates on a dual-component model using Python's `asyncio`:

1. **AISstream Subscriber (Background Task)**:
   - Connects to `wss://stream.aisstream.io/v0/stream`.
   - Loads the API key from environment variables (`AISSTREAM_API_KEY`).
   - Subscribes to the configured bounding boxes (e.g., Port of Barcelona).
   - Listens to incoming WebSocket frames and parses `PositionReport` and other relevant AIS message types.
   - Updates the in-memory vessel registry in real time.

2. **MCP Tool Handlers (Request-Response)**:
   - Exposes tools to client applications (e.g., Claude Desktop, LLMs).
   - Queries the local in-memory vessel registry.
   - Performs spatial filtering (using the Haversine formula) to locate vessels near specific coordinates.

```mermaid
graph TD
    AIS[AISstream.io WebSocket] -->|JSON Streams| BG[Background Subscriber Task]
    BG -->|Update/Write| Cache[(In-Memory Vessel Store)]
    Client[MCP Client / LLM] -->|Call Tool| Server[port-watch-mcp Server]
    Server -->|Read/Query| Cache
    Server -->|Tool Response| Client
```

---

## Data Model (In-Memory Cache)

Vessels are stored in a standard Python dictionary `vessels: dict[int, dict]` where the key is the vessel's unique **MMSI** (`UserID` from the AIS stream).

For each vessel, the cached data structure maintains:

| Field | Type | Description | Source Field |
| :--- | :--- | :--- | :--- |
| `mmsi` | `int` | Maritime Mobile Service Identity | `UserID` |
| `name` | `str` | Name of the vessel (optional / empty if unknown) | `StaticData.VesselName` or `ShipName` |
| `latitude` | `float` | Current latitude | `PositionReport.Latitude` |
| `longitude` | `float` | Current longitude | `PositionReport.Longitude` |
| `speed_knots` | `float` | Speed over ground (SOG) | `PositionReport.Sog` |
| `course` | `float` | Course over ground (COG) | `PositionReport.Cog` |
| `heading` | `int` | True heading in degrees (0-359) | `PositionReport.TrueHeading` |
| `nav_status` | `int` / `str` | Navigation status (e.g., Underway, Anchored) | `PositionReport.NavigationalStatus` |
| `last_updated` | `str` | ISO 8601 Timestamp of when the report was received | Generated on receipt |

---

## MCP Tools Specification

### 1. `get_vessels_in_area`

Queries the active in-memory cache and returns a list of all vessels within a specified circular radius of a geographic coordinate.

#### Input Parameters
The tool expects a JSON object with the following schema:
- `lat` (number, required): Latitude of the center point (decimal degrees).
- `lon` (number, required): Longitude of the center point (decimal degrees).
- `radius_km` (number, required): Search radius in kilometers.

#### Processing Logic
1. Iterate over all cached vessels in the registry.
2. Compute the distance $d$ in kilometers between `(lat, lon)` and `(vessel.latitude, vessel.longitude)` using the Haversine formula:
   $$d = 2r \arcsin\left(\sqrt{\sin^2\left(\frac{\Delta \phi}{2}\right) + \cos(\phi_1)\cos(\phi_2)\sin^2\left(\frac{\Delta \lambda}{2}\right)}\right)$$
   Where $r = 6371\text{ km}$, $\phi$ is latitude, and $\lambda$ is longitude in radians.
3. If $d \le \text{radius\_km}$, append the vessel object (along with calculated distance) to the results list.
4. Return the list.

#### Output Format
```json
[
  {
    "mmsi": 224123450,
    "name": "BARCELONA EXPRESS",
    "latitude": 41.3521,
    "longitude": 2.1643,
    "speed_knots": 12.4,
    "course": 180.5,
    "heading": 181,
    "nav_status": "Under way using engine",
    "distance_km": 1.45,
    "last_updated": "2026-06-21T10:00:00Z"
  }
]
```

---

### 2. `get_port_traffic_summary`

Returns a high-level summary of vessel counts within a specified circular radius of a geographic coordinate.

#### Input Parameters
The tool expects a JSON object with the following schema:
- `lat` (number, required): Latitude of the center point (decimal degrees).
- `lon` (number, required): Longitude of the center point (decimal degrees).
- `radius_km` (number, required): Search radius in kilometers.

#### Processing Logic
1. Retrieve all vessels within the circular radius using the same spatial filtering logic as `get_vessels_in_area`.
2. Categorize each vessel based on its navigation status and/or speed:
   - **Anchored**: Navstatus value indicating "At anchor" (usually `1`) or "Moored" (usually `5`), or if navstatus is undefined, speed_knots $\le 0.5$.
   - **Moving**: Speed over ground (SOG) $> 0.5$ knots and not explicitly in an anchored status.
3. Count total vessels, moving vessels, and anchored vessels.

#### Output Format
```json
{
  "total_vessels": 12,
  "moving_vessels": 4,
  "anchored_vessels": 8,
  "radius_km": 5.0,
  "center": {
    "lat": 41.35,
    "lon": 2.16
  }
}
```

---

## Configuration and Run Requirements

- **API Authorization**: Reads the `AISSTREAM_API_KEY` from the environment or a `.env` file.
- **Bounding Boxes**: The subscription coordinates (e.g. for Barcelona: `[[[41.30, 2.10], [41.40, 2.25]]]`) will be defined during startup.
- **Process management**: Since MCP tools are synchronous/asynchronous handlers triggered by stdio, the server must run an event loop that runs the background connection alongside the MCP stdio communication loop.
