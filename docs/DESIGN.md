# System Architecture

## Overview
The architecture is designed as a modular, decoupled data pipeline optimized for real-time edge intelligence. It ingests raw CCTV video feeds, applies deep learning-based object detection and tracking, structures spatial-temporal states into unified events, and exposes an asynchronous API to power an analytical dashboard.

```
[Raw CCTV Feed] ──> [YOLOv8n + ByteTrack (1 FPS)] ──> [Structured Events]
                                                             │
[Live HTML Dashboard] <── (2s Polling) <── [FastAPI API] <───┘
```

---

## Components

### 1. Detection Layer
* **Stack:** YOLOv8n + ByteTrack
* **Implementation:** Processes incoming frames at a throttled rate of 1 Frame Per Second (FPS). Downsampling from traditional 30 FPS to 1 FPS drastically cuts compute overhead by 96.6% while perfectly preserving macro-level visitor dynamics (e.g., foot traffic patterns, dwell times, and zone occupancy) that do not require millisecond-level precision.

### 2. Event Schema
* **Structure:** Implements a unified telemetry schema payload tracking critical properties like `visitor_id`, `zone_id`, `entry_timestamp`, `exit_timestamp`, and an extensible `metadata` object. This decouples downstream analytical systems from the raw tracking engine, turning unstructured pixels into relational state telemetry.

### 3. Intelligence API
* **Stack:** FastAPI
* **Implementation:** Outlines a high-performance, asynchronous web layer exposing 6 specialized endpoints (covering live occupancy metrics, spatial heatmaps, historical ingress/egress trends, staff logs, conversion calculations, and pipeline health checks).

### 4. Dashboard
* **Stack:** Light HTML5 / TailwindCSS / Vanilla JavaScript
* **Implementation:** A low-latency consumer interface utilizing asynchronous client-side polling with a strict 2-second interval. This ensures real-time operational observability without introducing the persistent connection management overhead of WebSockets.

---

## AI-Assisted Decisions

### 1. Staff Detection Threshold
* **Options Considered:** Uniform Color Segmentation (via HSV Color Space), Position-Based Spatial Heuristics
* **AI Suggestion:** Use uniform color detection via HSV thresholding to isolate staff uniform colors.
* **Decision:** **Position-Based Spatial Heuristics**

#### Rationale
* **Environmental Resilience:** Color-space thresholding (HSV) is notoriously fragile under dynamic indoor lighting environments, suffering from color shifts due to shadows, seasonal ambient light changes, or minor variations in uniform fabrics. 
* **Zero Processing Overhead:** Instead of introducing a secondary image processing layer to parse color histograms for every detected bounding box, the position-based heuristic leverages structural environmental invariants. Staff members naturally occupy predictable, stationary spatial zones (e.g., service counters, cash registers) for extended periods. Filtering by coordinate boundaries and dwell time thresholds accurately isolates staff from transient customers with zero computer vision overhead.

### 2. Re-Entry Matching
* **Options Considered:** Deep Appearance Embeddings (e.g., OSNet), Spatial IoU-Based Bounding Box Matching
* **AI Suggestion:** Deploy a Re-Identification (Re-ID) neural network model like OSNet to match appearance vectors.
* **Decision:** **Spatial IoU-Based Bounding Box Matching**

#### Rationale
* **Compute Constraints:** Deep learning Re-ID models introduce immense inference latency, requiring heavy floating-point operations to extract and compare feature maps. This would immediately bottleneck our 1 FPS pipeline on low-tier edge infrastructure.
* **Spatial Continuity:** Because the cameras are completely static and fixed, frame-to-frame spatial continuity is highly preserved even at 1 FPS. Intersection-over-Union (IoU) matching of bounding boxes across sequential temporal windows offers near-instantaneous $O(1)$ validation, keeping track trajectories unbroken without the massive resource allocation required by deep embedding spaces.

### 3. Conversion Rate Formula
* **Options Considered:** Multi-Session Graph Window Correlation, 5-Minute Temporal Look-Back Window
* **AI Suggestion:** Implement a session-window correlation graph to track complex, extended customer paths before matching to sales data.
* **Decision:** **5-Minute Temporal Look-Back Window**

#### Rationale
* **Pipeline Simplicity & Low Memory Footprint:** Complex session graphs require maintaining large, volatile, long-running global states in memory and handling complex out-of-order edge cases. 
* **Pragmatic Analytical Approximation:** Analyzing local customer behavior shows a high probability matching window between zone entry/dwell patterns and point-of-sale transactions. A strict 5-minute rolling look-back window discretizes this temporal correlation seamlessly. It meets product reporting requirements with predictable, lightweight state lookups, yielding high-accuracy conversion metrics without over-engineering the state machine.