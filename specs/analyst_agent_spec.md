# Analyst Agent Specification: Congestion Detection & Historical Baseline Analysis

This document outlines the design and specification for the **Analyst Agent**, a component of the Port Watch Agent. The Analyst Agent is responsible for monitoring port traffic density, maintaining historical sample data, calculating dynamic baselines, and flagging port congestion anomalies.

---

## 1. Industry Context & Background

Port congestion is a complex, multi-dimensional issue. In the maritime industry, there is no universal threshold (e.g., a static number of vessels) that defines "congestion" because ports vary drastically in size, berth capacity, infrastructure, and traffic volume. Instead, port congestion is typically measured and analysed using relative indicators:

- **Berth Occupancy**: The percentage of time that berths are occupied by vessels.
- **Vessel Waiting Time / Turnaround Time**: The time vessels spend waiting at anchorages before they can berth.
- **Anchorage Counts & Anchorage Ratio**: The number and proportion of vessels waiting in anchorage zones versus those active (moving or berthing).

To accurately detect congestion, an agent must establish a port-specific **historical baseline** for these metrics. The Analyst Agent implements this by calculating the **median anchorage ratio** over a sliding historical window. This relative baseline approach ensures that the congestion alert thresholds adapt to the specific traffic characteristics of the monitored port (such as the Port of Barcelona).

---

## 2. Architecture & Data Flow

The Analyst Agent runs as a periodic process alongside the core MCP server. It interacts with the server's tools to retrieve live vessel statistics, processes this data, and logs it to a local persistent file.

```mermaid
graph TD
    AA[Analyst Agent] -->|1. Periodically Calls| TS[MCP Tool: get_port_traffic_summary]
    TS -->|2. Returns Traffic Data| AA
    AA -->|3. Appends Sample & Calculates Ratio| Hist[(traffic_history.json)]
    AA -->|4. Reads History| Hist
    AA -->|5. Calculates Median Baseline & Congestion| Alarm{Threshold Evaluator}
    Alarm -->|Exceeds Baseline by >60%| H[High Congestion]
    Alarm -->|Exceeds Baseline by >30%| E[Elevated Congestion]
    Alarm -->|Otherwise| N[Normal Traffic]
```

---

## 3. Data Schema & Persistence

The history of traffic samples is persisted in a local JSON file named `traffic_history.json`.

### 3.1 Historical Sample Data Structure
Each sample in the list contains the raw numbers retrieved from the MCP server, the calculated `anchored_ratio`, and a timestamp.

```json
[
  {
    "timestamp": "2026-06-21T12:00:00Z",
    "total_vessels": 15,
    "moving_vessels": 5,
    "anchored_vessels": 10,
    "anchored_ratio": 0.6667
  },
  {
    "timestamp": "2026-06-21T12:15:00Z",
    "total_vessels": 18,
    "moving_vessels": 4,
    "anchored_vessels": 14,
    "anchored_ratio": 0.7778
  }
]
```

### 3.2 Key Fields
- `timestamp`: ISO 8601 UTC timestamp of the sample collection.
- `total_vessels`: Total count of vessels in the monitored area.
- `moving_vessels`: Count of vessels moving (speed > 0.5 knots).
- `anchored_vessels`: Count of vessels at anchor or moored.
- `anchored_ratio`: The ratio of anchored vessels to total vessels, defined as:
  $$\text{anchored\_ratio} = \frac{\text{anchored\_vessels}}{\text{total\_vessels}}$$
  *(Note: If `total_vessels` is 0, `anchored_ratio` defaults to 0.0)*

---

## 4. Congestion Analysis Algorithm

At each interval, the Analyst Agent performs the following steps:

### Step 1: Fetch Live Data
The agent invokes the MCP tool `get_port_traffic_summary` for the configured port coordinates and radius.

### Step 2: Compute and Append Sample
1. Calculate the current `anchored_ratio`.
2. Append the new sample record to `traffic_history.json`.
3. Save the file.

### Step 3: Baseline Calculation
- **Minimum Sample Requirement**: The agent requires at least **5 historical samples** (including the current one) before performing baseline evaluation. If less than 5 samples exist, the status remains `"normal"` (or `"initializing"`).
- **Median Baseline**: Compute the **median** value of `anchored_ratio` from all historical samples in `traffic_history.json`. The median is chosen over the mean to reduce the impact of temporary outlier spikes in traffic.

### Step 4: Congestion Threshold Evaluation
Let $R_{\text{current}}$ be the current `anchored_ratio` and $B_{\text{median}}$ be the calculated median baseline.

Compute the percentage increase of the current ratio relative to the baseline:
$$\Delta\% = \frac{R_{\text{current}} - B_{\text{median}}}{B_{\text{median}}} \times 100$$
*(Note: If $B_{\text{median}} = 0$, $\Delta\%$ is defined as 0.0)*

The congestion status is classified based on the following rules:

| Condition | Congestion Status Flag | Description |
| :--- | :--- | :--- |
| $\Delta\% > 60\%$ | `"high_congestion"` | Critical traffic buildup. Anchorage ratio exceeds historical median by more than 60%. |
| $\Delta\% > 30\%$ | `"elevated_congestion"` | Early warning sign. Anchorage ratio exceeds historical median by more than 30%. |
| $\Delta\% \le 30\%$ | `"normal"` | Port operations are running within standard baseline bounds. |

---

## 5. Execution Details & Config

- **Interval**: The agent runs query cycles periodically (e.g., every 15 minutes, or a configurable value).
- **Target Coordinates**: Reads port configuration coordinates (e.g., `PORT_LAT`, `PORT_LON`, `PORT_RADIUS_KM` environment variables) to match the MCP server subscription.
- **Client Integration**: The Analyst Agent acts as an MCP client. It connects to the `port-watch-mcp` server using stdio transport.
- **Reporting**: When congestion changes status, the agent logs an alert and can optionally trigger external notifications or expose its status via custom report endpoints.
