# Engineering Decisions

## 1. Detection Model — YOLOv8n

* **Options Considered:** YOLOv8 (Standard/Large), RT-DETR, MediaPipe
* **AI Suggestion:** YOLOv8 (as a balanced baseline for speed and accuracy)
* **Decision:** **YOLOv8n (Nano)**

### Rationale
* **Edge-Ready Real-Time Inference:** While RT-DETR offers excellent accuracy via transformers, its computational overhead is too heavy for real-time video feeds without dedicated, high-end server GPUs. YOLOv8n provides an ultra-lightweight architecture optimized for high frame rates (FPS) even on constrained hardware or CPU-bound environments.
* **Sufficient Feature Representation:** MediaPipe is highly optimized for localized tasks like hand or face tracking, but lacks the robust, pre-trained generalized object detectors needed for complex, multi-class environments (like vehicle and traffic tracking).
* **Optimal Speed/Accuracy Trade-off:** The "Nano" variant minimizes inference latency significantly compared to larger YOLO variants, while still maintaining a highly acceptable mean Average Precision (mAP) for distinct, macroscopic target classes (e.g., cars, trucks, bikes). 

---

## 2. Event Schema Design

* **Options Considered:** Flat Schema, Fully Nested Schema, Event Sourcing
* **Decision:** **Hybrid Flat Schema with Nested Metadata**

### Rationale
* **Query Performance & Indexing:** Keeping core operational fields—such as `event_id`, `timestamp`, and `event_type`—at the root level allows for rapid indexing, filtering, and stream-routing without the serialization overhead of parsing deep JSON trees.
* **Extensibility without Schema Bloat:** Different events yield wildly different data points (e.g., a "zone_entry" event needs coordinates and tracking IDs, while a "density_alert" event only needs count and threshold metrics). Encapsulating these varying data points inside a single nested `metadata` object keeps the root schema clean and allows future event types to be introduced without requiring database migrations or breaking downstream consumers.
* **Decoupled Architecture:** Event sourcing introduces unnecessary architectural complexity (such as managing append-only logs and projection states) for the scope of this real-time pipeline.

---

## 3. In-Memory Storage vs. Database

* **Options Considered:** SQLite, PostgreSQL, In-Memory Dictionary (`dict`)
* **Decision:** **In-Memory Python Dictionary**

### Rationale
* **Zero I/O Bottlenecks:** For a continuous video feed, state changes happen frame by frame. Introducing a traditional relational database like PostgreSQL or a file-based system like SQLite introduces heavy disk I/O, connection pooling, and serialization overhead that can easily choke the ingestion pipeline.
* **$O(1)$ Lookups for Ephemeral State:** The primary requirement is tracking active object states across consecutive frames. A native Python dictionary provides $O(1)$ time complexity for insertions, updates, and lookups, keeping the processing loop tightly aligned with the video frame rate.
* **Scoped Lifecycle for the Demo:** Because the target scope is a self-contained, 20-minute video demonstration, data persistence across system crashes or restarts is non-critical. The state only needs to live as long as the video stream runs, making the lightweight, zero-configuration nature of an in-memory dictionary the most pragmatic engineering choice.