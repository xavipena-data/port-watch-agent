import json
import os
import sys
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from the .env file
load_dotenv()

# Configuration settings
PREDICTION_WINDOW_SAMPLES = int(os.getenv("PREDICTION_WINDOW_SAMPLES", "10"))
TREND_STABILITY_THRESHOLD = float(os.getenv("TREND_STABILITY_THRESHOLD", "0.00001"))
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
    script_dir = os.path.dirname(os.path.abspath(__file__))
    history_path = os.path.join(script_dir, HISTORY_FILE)
    if not os.path.exists(history_path):
        return []
    try:
        with open(history_path, "r") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except (json.JSONDecodeError, IOError):
        return []

def run_prediction():
    history = load_history()
    total_samples = len(history)

    # Minimum sample validation
    if total_samples < 3:
        print("Insufficient data: Need at least 3 samples to perform trend prediction.")
        return

    # Extract the last N samples (or all samples if fewer than N)
    window_size = min(PREDICTION_WINDOW_SAMPLES, total_samples)
    window = history[-window_size:]

    try:
        # Convert timestamps to relative seconds (x_i = t_i - t_0)
        timestamps = [datetime.fromisoformat(s["timestamp"]).timestamp() for s in window]
        ratios = [s["anchored_ratio"] for s in window]
    except Exception as e:
        print(f"[ERROR] Failed to parse timestamps or ratios: {e}", file=sys.stderr)
        return

    t0 = timestamps[0]
    x = [t - t0 for t in timestamps]
    y = ratios
    N = len(window)

    # Perform simple OLS linear regression calculations
    sum_x = sum(x)
    sum_y = sum(y)
    sum_xx = sum(xi * xi for xi in x)
    sum_xy = sum(xi * yi for xi, yi in zip(x, y))

    denom = N * sum_xx - sum_x * sum_x
    if denom == 0:
        m = 0.0
        c = sum_y / N
    else:
        m = (N * sum_xy - sum_x * sum_y) / denom
        c = (sum_y - m * sum_x) / N

    # Classify the trend direction based on the stability threshold
    if m >= TREND_STABILITY_THRESHOLD:
        trend_direction = "INCREASING"
    elif m <= -TREND_STABILITY_THRESHOLD:
        trend_direction = "DECREASING"
    else:
        trend_direction = "STABLE"

    # Calculate median baseline over ALL historical samples
    all_ratios = [s["anchored_ratio"] for s in history]
    median_baseline = calculate_median(all_ratios)

    # Current anchored ratio from the latest sample
    current_ratio = ratios[-1]

    # Calculate threshold targets
    target_elevated = median_baseline * 1.30
    target_high = median_baseline * 1.60

    print("=== Predictor Agent Analysis ===")
    print(f"Samples Analyzed:  {window_size}")
    print(f"Trend Direction:   {trend_direction}")
    print(f"Trend Slope (m):   {m:+.6f} / sec ({m * 3600:+.4f} / hour)")
    print(f"Current Ratio:     {current_ratio:.4f}")
    print(f"Median Baseline:   {median_baseline:.4f}")
    print()

    # Projection Output
    if trend_direction == "INCREASING":
        print("Projection:")
        
        # Elevated Threshold projection
        if current_ratio >= target_elevated:
            print(f"- Elevated Threshold ({target_elevated:.4f}): Projecting 0.00 minutes to reach (already reached).")
        else:
            minutes_to_elevated = (target_elevated - current_ratio) / (m * 60)
            print(f"- Elevated Threshold ({target_elevated:.4f}): Projecting {minutes_to_elevated:.2f} minutes to reach.")

        # High Threshold projection
        if current_ratio >= target_high:
            print(f"- High Threshold ({target_high:.4f}):     Projecting 0.00 minutes to reach (already reached).")
        else:
            minutes_to_high = (target_high - current_ratio) / (m * 60)
            print(f"- High Threshold ({target_high:.4f}):     Projecting {minutes_to_high:.2f} minutes to reach.")
    else:
        print("Projection:")
        print("No congestion escalation is projected under current stable/decreasing trend.")

if __name__ == "__main__":
    run_prediction()
