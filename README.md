# Port Watch Agent 🚢

A multi-agent maritime traffic monitoring system for the Port of Barcelona, built as a capstone project for the [Kaggle 5-Day AI Agents Intensive](https://kaggle.com/competitions/vibecoding-agents-capstone-project).

![Dashboard screenshot](docs/dashboard.png)

---

## What it does

Port Watch Agent monitors live vessel traffic in a configurable port area and produces actionable intelligence for port operators:

- **Live AIS data** ingested via WebSocket from AISstream.io
- **Congestion detection** using dynamic baseline (historical median anchored ratio)
- **Trend projection** via OLS linear regression — projects minutes to elevated/high congestion
- **Executive reports** generated in natural language by Gemini via Google ADK
- **Interactive dashboard** with live vessel map, KPIs, occupancy bar, and trend cards
- **Resilient fallback** — when the live feed is unavailable, the system serves the last known good state with a clear visual indicator

---

## Architecture

```
AISstream.io WebSocket
        │
        ▼
┌─────────────────────┐
│   mcp_server.py     │  FastMCP server — ingests AIS stream, caches vessels
│   (FastMCP)         │  in memory. Exposes 2 MCP tools:
│                     │  · get_vessels_in_area
│                     │  · get_port_traffic_summary
└────────┬────────────┘
         │ MCP (stdio)
         ▼
┌─────────────────────┐
│   analyst_agent.py  │  Samples port traffic every N seconds.
│                     │  Computes dynamic baseline (median anchored_ratio).
│                     │  Classifies congestion: normal / elevated / high.
│                     │  Writes traffic_history.json.
└────────┬────────────┘
         │ reads traffic_history.json
         ▼
┌─────────────────────┐
│  predictor_agent.py │  OLS linear regression on last N samples.
│                     │  Projects minutes to elevated/high congestion.
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│  reporter_agent.py  │  Google ADK LlmAgent + gemini-2.5-flash-lite.
│  (ADK + Gemini)     │  Follows .agent/skills/port-report-writer/SKILL.md.
│                     │  Generates 4-section executive report (Markdown).
│                     │  Saves reports/latest_data.json for the dashboard.
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│     server.py       │  Flask API — bridges dashboard ↔ Python backend.
│     (Flask)         │  Endpoints: / · /generate · /reports/ · /status
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│   dashboard.html    │  Leaflet.js map, KPI cards, occupancy bar,
│   (Leaflet.js)      │  trend cards, vessel popups, fallback banner.
└─────────────────────┘
```

---

## Agent Skill

The reporter agent is guided by a custom Agent Skill defined in `.agent/skills/port-report-writer/SKILL.md`. The skill specifies:

- Trigger conditions (keywords: "port report", "congestion status", etc.)
- A strict 4-section report structure: Executive Summary · Traffic Snapshot · Congestion Assessment · Operational Trend & Outlook
- Tone guidelines (plain English, no data science jargon, actionable language)

---

## Fallback system

AISstream.io is a beta service with no SLA. When the live feed is silent for more than 60 seconds, the system:

1. Detects the silence via `monitor_fallback()` background task
2. Loads `fallback_vessels.json` (last known vessel snapshot)
3. Writes `reports/fallback_state.json` so all components are aware
4. Dashboard displays a yellow banner: *"⚠ Live feed unavailable — showing cached data from [timestamp]"*
5. When the live feed is restored, the system automatically switches back to live mode

---

## Tech stack

| Layer | Technology |
|---|---|
| AIS data source | AISstream.io WebSocket |
| MCP server | FastMCP 1.28.0 |
| Agent framework | Google ADK 2.3.0 |
| LLM | Gemini 2.5 Flash Lite |
| API server | Flask + flask-cors |
| Map | Leaflet.js 1.9.4 |
| Fonts | Space Grotesk + Inter |
| Language | Python 3.14 |

---

## Project structure

```
port-watch-agent/
├── mcp_server.py           # FastMCP server + AISstream WebSocket
├── analyst_agent.py        # Baseline computation + congestion classification
├── predictor_agent.py      # OLS trend projection
├── reporter_agent.py       # ADK + Gemini report generation
├── server.py               # Flask API server
├── dashboard.html          # Frontend dashboard
├── fallback_vessels.json   # Cached vessel snapshot for fallback mode
├── traffic_history.json    # Persistent traffic samples (auto-generated)
├── .env                    # API keys (not committed)
├── .gitignore
├── reports/
│   ├── latest_data.json    # Dashboard data (auto-generated)
│   ├── fallback_state.json # Fallback mode state (auto-generated)
│   └── port-report-*.md   # Generated reports
├── specs/
│   ├── mcp_server_spec.md
│   └── analyst_agent_spec.md
└── .agent/
    └── skills/
        └── port-report-writer/
            └── SKILL.md
```

---

## Setup

### Prerequisites

- Python 3.10+
- A free [AISstream.io](https://aisstream.io) API key
- A [Google AI Studio](https://aistudio.google.com) API key (Gemini)

### Installation

```bash
git clone https://github.com/xavipena-data/port-watch-agent.git
cd port-watch-agent
pip install -r requirements.txt
```

### Configuration

Create a `.env` file in the project root:

```env
AISSTREAM_API_KEY=your_aisstream_key_here
GOOGLE_API_KEY=your_google_api_key_here
PORT_LAT=41.35
PORT_LON=2.175
PORT_RADIUS_KM=7.0
SAMPLE_INTERVAL_SECONDS=30
```

### Running

Open two terminals:

**Terminal 1 — MCP server (AIS data ingestion):**
```bash
python mcp_server.py
```

**Terminal 2 — Flask API + dashboard:**
```bash
python server.py
```

Then open [http://localhost:5000](http://localhost:5000) in your browser.

Click **▶ Generate report** to fetch live data and produce an AI-generated executive report.

> **Note:** The MCP server needs ~60 seconds to warm up and populate the vessel cache from the AIS stream. If no live data is available, the fallback system activates automatically.

---

## How congestion is classified

The system uses a **dynamic baseline** rather than fixed thresholds — an approach aligned with IMO maritime traffic management guidelines:

- **Baseline** = median `anchored_ratio` across all historical samples
- **Elevated** = current ratio > baseline × 1.30 (more than 30% above median)
- **High** = current ratio > baseline × 1.60 (more than 60% above median)

This makes the system self-calibrating: it adapts to each port's natural traffic patterns without manual tuning.

---

## Supported ports

The dashboard includes a port selector with 10 pre-configured ports:

**Mediterranean:** Barcelona · Palamós · Valencia · Marseille · Genoa · Piraeus  
**Major world hubs:** Rotterdam · Singapore · Shanghai · Los Angeles

---

## Author

**Xavi Peña** — Data Analyst transitioning to Data & AI Engineering  
GitHub: [@xavipena-data](https://github.com/xavipena-data)  
Built as part of the Kaggle 5-Day AI Agents Intensive · June 2026
