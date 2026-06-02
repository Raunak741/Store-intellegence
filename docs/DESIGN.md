# System Architecture

## Overview

The system is designed as a complete pipeline that converts raw CCTV footage into business insights that store managers can actually use.

Instead of treating video processing and analytics as separate problems, the architecture connects them into a single flow. The detection layer observes customer movement, converts those observations into structured events, and sends them to the API. The API then calculates metrics, identifies anomalies, and exposes the results through REST endpoints and a live dashboard.

The overall flow is:

```text
Raw CCTV Video
      │
      ▼
YOLOv8n Detection + Tracking
      │
      ▼
Structured Behavioral Events
      │
      ▼
Event Ingestion Layer
      │
      ▼
Metrics & Analytics Engine
      │
      ▼
FastAPI Endpoints
      │
      ▼
Live Dashboard
```

The goal of this architecture is to keep each component focused on a single responsibility. This makes the system easier to maintain, test, and extend in the future.

---

# 1. Detection Layer

### Technologies

* YOLOv8n
* Object Tracking
* OpenCV

### Purpose

The detection layer is responsible for understanding what is happening inside the store.

The CCTV footage is processed frame by frame and every detected person is assigned a tracking ID. This allows the system to follow visitors as they move between different areas of the store.

Instead of processing every single frame, the pipeline analyzes the video at a lower rate. Customer behavior such as entering a store, visiting a zone, or standing in a billing queue happens over several seconds, so processing fewer frames significantly reduces computation while still preserving the information needed for business analytics.

The output of this layer is not video. Its output is structured events such as:

* ENTRY
* EXIT
* ZONE_ENTER
* ZONE_EXIT
* ZONE_DWELL
* BILLING_QUEUE_JOIN

This separates the computer vision logic from the business logic and makes the rest of the system independent of the underlying detection model.

---

# 2. Event Processing Layer

### Purpose

The event layer acts as the bridge between video understanding and analytics.

Once a customer action is detected, it is converted into a standard event format containing information such as:

* Visitor ID
* Store ID
* Camera ID
* Event Type
* Timestamp
* Zone Information
* Confidence Score

I chose this approach because downstream systems should not need to understand bounding boxes, image coordinates, or tracking algorithms.

Instead, they work with meaningful business events.

For example:

```json
{
  "visitor_id": "VIS_23",
  "event_type": "ZONE_ENTER",
  "zone_id": "BILLING"
}
```

This makes the API cleaner and allows future improvements to the detection layer without changing the analytics layer.

---

# 3. Intelligence API

### Technology

* FastAPI

### Purpose

The API is the central component of the system.

Its responsibility is to receive events, maintain visitor sessions, calculate store metrics, and expose analytics through REST endpoints.

The API provides:

* Event ingestion
* Visitor metrics
* Funnel analysis
* Heatmap generation
* Anomaly detection
* Health monitoring

I selected FastAPI because it is lightweight, easy to develop with, and provides automatic API documentation through Swagger.

Another advantage is that the request and response models can be validated automatically using Pydantic, which reduces the chance of invalid event data entering the system.

---

# 4. Analytics Engine

### Purpose

The analytics engine transforms raw events into useful business metrics.

This is where customer behavior becomes actionable information.

Examples include:

* Total Visitors
* Conversion Rate
* Average Zone Dwell Time
* Queue Depth
* Abandonment Rate

The engine continuously updates these values whenever new events arrive.

For conversion rate calculation, visitor sessions are correlated with POS transactions using a rolling time window. This allows the system to estimate which visitors completed purchases without requiring customer identity information.

---

# 5. Dashboard Layer

### Technologies

* HTML
* Tailwind CSS
* JavaScript

### Purpose

The dashboard provides a simple way to observe the system in real time.

Instead of querying API endpoints manually, users can see key metrics updating automatically.

The dashboard polls the API every few seconds and refreshes the displayed values.

This approach was chosen over WebSockets because it is simpler to implement, easier to debug, and more than sufficient for the update frequency required in this challenge.

---

# AI-Assisted Decisions

## 1. Staff Detection

### Options Considered

* Uniform color detection
* Position-based rules

### AI Suggestion

Use color detection to identify staff uniforms.

### Final Decision

Position-based heuristics.

### Why

During testing, color-based approaches were sensitive to lighting changes and camera quality.

Instead, I observed that staff members usually remain in specific areas such as billing counters for long periods of time.

Using location and behavior patterns produced more stable results while keeping the implementation simple.

---

## 2. Re-Entry Handling

### Options Considered

* Deep Re-ID models
* Tracking-based matching

### AI Suggestion

Use a dedicated Re-ID model.

### Final Decision

Tracking-based matching.

### Why

Re-ID models can improve accuracy but require additional computation and model management.

For this challenge, the cameras are fixed and visitors move predictably through the scene.

Maintaining tracking continuity was sufficient for handling most re-entry cases while keeping the pipeline lightweight.

---

## 3. Conversion Rate Calculation

### Options Considered

* Complex session graphs
* Time-window matching

### AI Suggestion

Use session graph correlation.

### Final Decision

5-minute look-back matching.

### Why

The challenge dataset provides anonymous POS transactions without customer IDs.

A simple time-based correlation between billing-zone activity and transaction timestamps was easier to implement, easier to explain, and produced meaningful conversion metrics without introducing unnecessary complexity.
