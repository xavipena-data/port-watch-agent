import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Load environment variables from the .env file
load_dotenv()

# Configuration settings
PORT_LAT = float(os.getenv("PORT_LAT", "41.35"))
PORT_LON = float(os.getenv("PORT_LON", "2.175"))
PORT_RADIUS_KM = float(os.getenv("PORT_RADIUS_KM", "7.0"))

# The sampling interval in seconds. 
# Defaults to 30 seconds for quick development and demonstration purposes.
# For production deployments, a longer interval like 900 seconds (15 minutes) is recommended.
SAMPLE_INTERVAL_SECONDS = int(os.getenv("SAMPLE_INTERVAL_SECONDS", "30"))

HISTORY_FILE = "traffic_history.json"

def calculate_median(values: list[float]) -> float:
    """Calculate the median of a list of numeric values."""
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    if n % 2 == 1:
        return sorted_vals[n // 2]
    else:
        return (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / 2.0

def load_history() -> list[dict]:
    """Load historical traffic samples from the persistent JSON file."""
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except (json.JSONDecodeError, IOError) as e:
        print(f"[WARN] Failed to read or parse {HISTORY_FILE}: {e}. Starting with empty history.", file=sys.stderr)
        return []

def save_history(history: list[dict]):
    """Save the updated list of historical traffic samples to the persistent JSON file."""
    try:
        with open(HISTORY_FILE, "w") as f:
            json.dump(history, f, indent=2)
    except IOError as e:
        print(f"[ERROR] Failed to save history to {HISTORY_FILE}: {e}", file=sys.stderr)

async def run_analyst():
    # Load existing history
    history = load_history()
    print(f"Loaded {len(history)} historical samples from {HISTORY_FILE}")

    # Set up parameters to spawn the local MCP server as a subprocess
    script_dir = os.path.dirname(os.path.abspath(__file__))
    server_script = os.path.join(script_dir, "mcp_server.py")
    
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_script],
        env=os.environ.copy()
    )

    print(f"Connecting to MCP server at {server_script} using stdio...")
    try:
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                print("Session established. Initializing...")
                await session.initialize()
                print("MCP client initialized successfully.")

                while True:
                    print("\n--- Querying Port Traffic Summary ---")
                    try:
                        # Invoke the port traffic summary tool
                        result = await session.call_tool(
                            "get_port_traffic_summary",
                            arguments={
                                "lat": PORT_LAT,
                                "lon": PORT_LON,
                                "radius_km": PORT_RADIUS_KM
                            }
                        )
                        
                        # Extract and parse the JSON string response
                        if not result.content or len(result.content) == 0:
                            raise ValueError("Empty response content from tool")
                        
                        summary_str = result.content[0].text
                        summary = json.loads(summary_str)
                        
                        total = summary.get("total_vessels", 0)
                        moving = summary.get("moving_vessels", 0)
                        anchored = summary.get("anchored_vessels", 0)
                        
                        # Calculate anchored ratio
                        anchored_ratio = float(anchored) / float(total) if total > 0 else 0.0
                        
                        # Create new sample record
                        sample = {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "total_vessels": total,
                            "moving_vessels": moving,
                            "anchored_vessels": anchored,
                            "anchored_ratio": round(anchored_ratio, 4)
                        }
                        
                        # Persist sample
                        history.append(sample)
                        save_history(history)
                        
                        # Perform analysis
                        num_samples = len(history)
                        if num_samples < 5:
                            status = "normal"
                            status_detail = f"normal (accumulating samples: {num_samples}/5)"
                            median_baseline = 0.0
                            delta_pct = 0.0
                        else:
                            # Calculate median baseline using all historical samples
                            ratios = [s["anchored_ratio"] for s in history]
                            median_baseline = calculate_median(ratios)
                            
                            # Calculate percentage difference relative to median baseline
                            if median_baseline == 0.0:
                                delta_pct = 0.0
                            else:
                                delta_pct = ((anchored_ratio - median_baseline) / median_baseline) * 100.0
                            
                            # Determine congestion status flag based on thresholds
                            if delta_pct > 60.0:
                                status = "high_congestion"
                            elif delta_pct > 30.0:
                                status = "elevated_congestion"
                            else:
                                status = "normal"
                                
                            status_detail = f"{status} ({delta_pct:+.2f}% vs baseline)"
                            
                        # Console output
                        print(f"Timestamp:        {sample['timestamp']}")
                        print(f"Total Vessels:    {total}")
                        print(f"Moving / Anchored:{moving} / {anchored}")
                        print(f"Anchored Ratio:   {anchored_ratio:.4f}")
                        if num_samples >= 5:
                            print(f"Median Baseline:  {median_baseline:.4f}")
                            print(f"Delta:            {delta_pct:+.2f}%")
                        else:
                            print("Median Baseline:  Calculating (waiting for 5 samples)...")
                        print(f"Congestion Status:{status_detail.upper()}")
                        
                    except Exception as e:
                        print(f"[ERROR] Cycle execution failed: {e}", file=sys.stderr)
                        
                    # Wait for the configured interval before the next query
                    await asyncio.sleep(SAMPLE_INTERVAL_SECONDS)
                    
    except asyncio.CancelledError:
        print("\nAnalyst Agent task cancelled.")
    except Exception as e:
        print(f"\n[FATAL] Stdio connection error or subprocess failed: {e}", file=sys.stderr)

if __name__ == "__main__":
    try:
        asyncio.run(run_analyst())
    except KeyboardInterrupt:
        print("\nExiting Analyst Agent...")
