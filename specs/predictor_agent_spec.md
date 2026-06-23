# Predictor Agent Specification: Linear Congestion Trend Projection

This document outlines the design and specification for the **Predictor Agent**, a component designed to analyze historical traffic logs, fit linear trends, and forecast potential port congestion escalation times.

---

## 1. Context & Model Limitations

> [!WARNING]
> **Forecasting Limitation Warning:**
> The method outlined in this specification uses **simple linear regression** for trend projection. This is intended strictly for demonstration and basic trend-tracking purposes. It is **not** a production-grade maritime forecasting model.
>
> Real-world maritime traffic forecasting is highly non-linear and must account for:
> - **Seasonality & Diurnal Patterns**: Port arrivals often peak at specific times of day or days of the week based on liner shipping schedules.
> - **Vessel Scheduling / AIS ETA**: Expected time of arrival (ETA) data from upcoming vessels.
> - **Physical Limitations**: Berth capacity constraints, pilot/tug availability, and anchorage size limitations.
> - **External Factors**: Meteorological conditions, labor availability, labor disputes, and upstream supply chain delays.

---

## 2. Architecture & Data Flow

The Predictor Agent reads from the persistent `traffic_history.json` file populated by the Analyst Agent. It runs as a periodic CLI query tool or background agent.

```mermaid
graph TD
    Hist[(traffic_history.json)] -->|1. Reads Historical Samples| PA[Predictor Agent]
    PA -->|2. Extracts Last N Samples| Reg[Linear Regression Solver]
    Reg -->|3. Calculates Slope & Intercept| Fore{Forecast Evaluator}
    Fore -->|4. Projects time to targets| Out[Console / Alert Report]
```

---

## 3. Configuration

The Predictor Agent retrieves configuration options from environment variables:

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `PREDICTION_WINDOW_SAMPLES` | `int` | `10` | The number of recent samples ($N$) to use for fitting the regression line. |
| `TREND_STABILITY_THRESHOLD` | `float` | `0.00001` | Slope threshold ($\epsilon$) in ratio change per second. Values within $[-\epsilon, \epsilon]$ are classified as stable. |

---

## 4. Mathematical Methodology

Let the last $N$ samples selected from `traffic_history.json` be represented by coordinates $(t_i, y_i)$ for $i = 0, 1, \dots, N-1$:
- $y_i$ is the `anchored_ratio` of the sample.
- $t_i$ is the Unix timestamp (seconds since Epoch) of the sample.

To avoid numerical precision issues when computing regression statistics on large timestamps, we define relative time coordinates $x_i$ as:
$$x_i = t_i - t_0$$
where $t_0$ is the timestamp of the oldest sample in the window.

### 4.1 Simple Linear Regression Formulas
The linear trend is represented by the line equation:
$$y = mx + c$$
Where:
- $m$ is the slope (change in `anchored_ratio` per second).
- $c$ is the y-intercept.

The slope $m$ is computed using the ordinary least squares (OLS) formula:
$$m = \frac{N \sum_{i=0}^{N-1} (x_i y_i) - \left(\sum_{i=0}^{N-1} x_i\right) \left(\sum_{i=0}^{N-1} y_i\right)}{N \sum_{i=0}^{N-1} (x_i^2) - \left(\sum_{i=0}^{N-1} x_i\right)^2}$$

The y-intercept $c$ is computed as:
$$c = \frac{\sum_{i=0}^{N-1} y_i - m \sum_{i=0}^{N-1} x_i}{N}$$

### 4.2 Trend Classification
Let $\epsilon$ be the `TREND_STABILITY_THRESHOLD`. The trend direction is classified as:

- **`increasing`**: If $m \ge \epsilon$
- **`decreasing`**: If $m \le -\epsilon$
- **`stable`**: If $-\epsilon < m < \epsilon$

---

## 5. Congestion Projection Algorithm

If the trend is classified as **`increasing`** (meaning congestion is growing), the agent projects the time remaining until port thresholds are reached.

Let:
- $R_{\text{current}}$ be the current `anchored_ratio` (value from the latest sample).
- $B_{\text{median}}$ be the median baseline computed from **all** historical samples in `traffic_history.json`.

We calculate the threshold target ratios:
- **Elevated Congestion Target**: $T_{\text{elevated}} = B_{\text{median}} \times 1.30$
- **High Congestion Target**: $T_{\text{high}} = B_{\text{median}} \times 1.60$

### 5.1 Projection Calculations (Minutes)

The number of minutes until each threshold is reached is calculated as:

#### Elevated Congestion
- If $R_{\text{current}} \ge T_{\text{elevated}}$, report **0.0 minutes** (already elevated).
- If $R_{\text{current}} < T_{\text{elevated}}$:
  $$\text{minutes\_to\_elevated} = \frac{T_{\text{elevated}} - R_{\text{current}}}{m \times 60}$$

#### High Congestion
- If $R_{\text{current}} \ge T_{\text{high}}$, report **0.0 minutes** (already highly congested).
- If $R_{\text{current}} < T_{\text{high}}$:
  $$\text{minutes\_to\_high} = \frac{T_{\text{high}} - R_{\text{current}}}{m \times 60}$$

### 5.2 Negative or Stable Trends
If the trend is **`decreasing`** or **`stable`**, the agent reports:
> "No congestion escalation is projected under current stable/decreasing trend."

---

## 6. Output Schema & CLI Report

When run, the Predictor Agent prints a summary to stdout:

```
=== Predictor Agent Analysis ===
Samples Analyzed:  10
Trend Direction:   INCREASING
Trend Slope (m):   +0.000035 / sec (+0.1260 / hour)
Current Ratio:     0.4500
Median Baseline:   0.3500

Projection:
- Elevated Threshold (0.4550): Projecting 2.38 minutes to reach.
- High Threshold (0.5600):     Projecting 52.38 minutes to reach.
```
If there are fewer than $N$ samples in `traffic_history.json`, the agent falls back to fitting the regression on all available samples, but requires a minimum of **3 samples** to run. If fewer than 3 samples exist, the agent logs:
> "Insufficient data: Need at least 3 samples to perform trend prediction."
