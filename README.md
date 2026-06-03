# 🏪 Purplle Intelligence API

An end-to-end computer vision pipeline and production-ready REST API that transforms raw CCTV footage into actionable offline retail analytics.

The system processes store video feeds, tracks customer journeys, correlates behavior with POS transactions, calculates conversion rates, and generates real-time operational insights through a live dashboard and API.

---

# 🚀 Quick Start

Get the API and dashboard running in minutes.

## 1. Clone the Repository

```bash
git clone https://github.com/Raunak741/Store-intellegence.git
cd Store-intellegence
```

## 2. Start the Application

```bash
docker compose up --build
```

Once the containers are running, access:

| Service          | URL                             |
| ---------------- | ------------------------------- |
| Live Dashboard   | http://localhost:8000/dashboard |
| Swagger API Docs | http://localhost:8000/docs      |
| Health Endpoint  | http://localhost:8000/health    |

---

# 📊 Features

### Customer Analytics

* Unique visitor tracking
* Session-based conversion rate calculation
* Zone dwell time analytics
* Store heatmaps
* Funnel analysis

### Operational Intelligence

* Billing queue monitoring
* Queue abandonment detection
* Conversion drop alerts
* Dead-zone detection
* Stale camera feed monitoring

### Production Features

* Dockerized deployment
* Structured logging
* Idempotent event ingestion
* Graceful error handling
* Automated test coverage

---

# 📹 Running the Detection Pipeline

The detection layer uses YOLOv8 and multi-object tracking to generate behavioral events from CCTV footage.

Run a video through the pipeline:

```bash
python pipeline/detect.py --reset "videos/CAM 2.mp4" STORE_BLR_002 CAM_BILLING_05
```

Use `--reset` when re-processing the same recording so the in-memory dashboard
does not include visitor IDs from earlier demo runs.

### Arguments

| Parameter  | Description             |
| ---------- | ----------------------- |
| video_path | Path to CCTV video file |
| store_id   | Store identifier        |
| camera_id  | Camera identifier       |

Supported Camera IDs:

```text
CAM_ENTRY_01
CAM_FLOOR_01
CAM_BILLING_05
```

The pipeline automatically streams generated events into:

```text
POST /events/ingest
```

---

# 📡 API Endpoints

## Ingest Events

```http
POST /events/ingest
```

Accepts batches of behavioral events and performs validation and deduplication.

---

## Store Metrics

```http
GET /stores/{store_id}/metrics
```

Returns:

* Unique Visitors
* Conversion Rate
* Average Zone Dwell Time
* Queue Depth
* Abandonment Rate

---

## Funnel Analytics

```http
GET /stores/{store_id}/funnel
```

Provides session-based conversion funnel:

```text
Entry
 ↓
Zone Visit
 ↓
Billing Queue
 ↓
Purchase
```

---

## Heatmap Analytics

```http
GET /stores/{store_id}/heatmap
```

Returns normalized zone activity scores for heatmap visualization.

---

## Active Anomalies

```http
GET /stores/{store_id}/anomalies
```

Detects:

* Queue Spikes
* Conversion Drops
* Dead Zones

---

## Service Health

```http
GET /health
```

Reports:

* Service Status
* Last Event Timestamp
* Stale Feed Warnings

---

# 🏗️ Repository Structure

```text
store-intelligence/
│
├── app/
│   ├── main.py
│   ├── ingestion.py
│   ├── metrics.py
│   ├── funnel.py
│   ├── anomalies.py
│   ├── health.py
│   └── models.py
│
├── pipeline/
│   ├── detect.py
│   ├── tracker.py
│   └── __init__.py
│
├── docs/
│   ├── DESIGN.md
│   └── CHOICES.md
│
├── templates/
│   ├── index.html
├── tests/
│   ├── test_anomalies.py 
│   └── test_metrics.py 
│
├── docker-compose.yml
├── requirements.txt
└── README.md
```

---

# 🛡️ Edge Cases Handled

### Re-Entry Detection

Customers who leave and re-enter are linked to the same visitor session.

### Staff Exclusion

Store staff are identified and excluded from customer analytics.

### Group Entry Handling

Multiple customers entering simultaneously are counted individually.

### Queue Monitoring

Tracks queue joins, queue growth, and abandonment behavior.

### Partial Occlusion

Maintains tracking consistency even when customers are partially hidden.

### Empty Store Periods

Handles zero-traffic scenarios without errors.

### Cross-Camera Tracking

Prevents double counting when camera coverage overlaps.

---

# 🧪 Testing

Run all tests:

```bash
pytest
```

Generate coverage report:

```bash
pytest --cov=app --cov=pipeline
```

---

# 📈 Business Metric

The primary KPI produced by the system is:

```text
Offline Store Conversion Rate
=
Visitors Who Purchased
÷
Total Unique Visitors
```

This metric enables store managers to identify bottlenecks, improve customer flow, and increase sales performance.

---

# 📄 Documentation

Additional project documentation:

* docs/DESIGN.md
* docs/CHOICES.md

These files explain architecture decisions, AI-assisted design choices, model selection rationale, and implementation trade-offs.
