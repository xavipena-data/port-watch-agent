---
name: Port Report Writer
description: Combines data from the Analyst and Predictor Agents to draft an executive port traffic and congestion report. Triggers on keywords like "port traffic report", "daily port report", "congestion executive summary", "operations status summary".
---

# Skill: Port Report Writer

This skill defines the process for analyzing port traffic metrics and compiling an executive congestion summary designed for a **Port Operations Manager**. It relies on inputs from both the Analyst Agent and the Predictor Agent to bridge raw traffic counts with predictive trends.

## 1. Do NOT Use For
- Running the live websocket AISstream subscriber process directly.
- Modifying vessel registry data models or database structures.
- General data visualization or table formatting tasks unrelated to maritime operations.
- General code editing or script debugging.

## 2. Trigger Keywords
- `port traffic report`
- `daily port report`
- `congestion summary`
- `executive port report`
- `port operations summary`

## 3. Data Collection Procedure
To execute this skill, the agent must gather the following inputs:

1. **Analyst Agent Output**:
   - Locate and inspect the latest sample entry in `traffic_history.json`.
   - Extract:
     - `timestamp` of the latest recording.
     - `total_vessels` currently in the monitored port area.
     - `moving_vessels` (active traffic).
     - `anchored_vessels` (stationary/anchored vessels).
     - `anchored_ratio` (percentage of vessels anchored).
     - Historical median baseline ratio (calculated across all samples).
     - Current congestion flag (`normal`, `elevated_congestion`, or `high_congestion`).

2. **Predictor Agent Output**:
   - Run the predictor agent (`python predictor_agent.py`) to obtain:
     - `Trend Direction`: (`INCREASING`, `DECREASING`, or `STABLE`).
     - `Trend Slope`: Rate of change in anchorage ratio (reported as change per hour).
     - `Congestion Projection`: Expected minutes to reach elevated or high congestion thresholds.

## 4. Report Structure & Content

The report must be written in plain English, using a professional, operations-focused tone (avoiding data science jargon like "OLS", "linear regression", "residuals", etc.).

### Section 1: Executive Summary
A 2-3 sentence overview of the current status.
- Example: *"Operations at the Port of Barcelona are currently stable. The anchorage occupancy remains within normal parameters, and no traffic bottlenecks are projected for the next operational shift."*

### Section 2: Traffic Snapshot
A simple summary of current vessel counts.
- **Total Monitored Vessels**: [Count]
- **Active / Transit Vessels**: [Count]
- **Vessels at Anchorage / Moored**: [Count]
- **Current Anchorage Occupancy Ratio**: [Percentage]%

### Section 3: Congestion Assessment
Compare the current anchorage occupancy ratio against the port's unique historical median baseline.
- State the baseline (e.g., *"The historical median anchorage occupancy for this area is 60.5%"*).
- State the difference (e.g., *"Current anchorage levels are 4% below the baseline"*).
- Provide the official status assessment (`NORMAL`, `ELEVATED CONGESTION`, or `HIGH CONGESTION`) and explain the reasoning.

### Section 4: Operational Trend & Outlook
Forecast future congestion based on the Predictor Agent's output.
- **Trend Direction**: [Increasing / Decreasing / Stable]
- **Hourly Change Rate**: [Percentage increase or decrease of anchorage ratio per hour]
- **Projections**:
  - If increasing: Provide estimated time (in minutes/hours) until the port is projected to reach *Elevated* or *High* congestion thresholds.
  - If stable/decreasing: Clearly state that *"No congestion buildup or escalation is expected based on current traffic patterns."*
