# Engineering Decisions

## 1. Detection Model Selection — YOLOv8n

### Options Considered

* YOLOv8n
* YOLOv8s / YOLOv8m
* RT-DETR
* MediaPipe

### Final Choice

**YOLOv8n (Nano)**

### Why I Chose It

The biggest requirement for this project was processing video continuously while keeping the system responsive. I initially looked at RT-DETR because it performs very well on object detection benchmarks, but it requires more computation and was slower during testing.

I also considered larger YOLO models such as YOLOv8s and YOLOv8m. While they can provide slightly better detection accuracy, they also increase inference time and resource usage. Since the challenge focuses on building a complete end-to-end system rather than maximizing model accuracy, I decided that faster processing was more important.

YOLOv8n gave the best balance between speed and accuracy. It was able to detect people reliably while running smoothly on my development machine. This made it easier to process CCTV footage in near real-time and keep the event pipeline flowing without delays.

Another advantage is that YOLOv8 has good documentation, active community support, and built-in tracking integration, which reduced development time and allowed me to focus on solving the business problem instead of spending most of the time tuning the model.

---

## 2. Event Schema Design

### Options Considered

* Completely flat schema
* Fully nested schema
* Event sourcing approach

### Final Choice

**Hybrid schema with core fields at the top level and additional details inside a metadata object**

### Why I Chose It

The API needs to work with different event types such as ENTRY, EXIT, ZONE_ENTER, ZONE_DWELL, and BILLING_QUEUE_JOIN. Some events contain only a few fields while others require extra information.

A completely flat schema would become difficult to maintain because every new event type would require adding more fields, many of which would remain empty most of the time.

A fully nested structure would be flexible but would make filtering and querying common fields more difficult.

To keep things simple, I placed important fields such as:

* event_id
* visitor_id
* event_type
* timestamp
* store_id

at the top level.

Additional information such as queue depth, session sequence, and zone-specific details are stored inside the metadata section.

This approach keeps the schema easy to read while still allowing future event types to be added without major changes.

---

## 3. Data Storage Strategy

### Options Considered

* PostgreSQL
* SQLite
* In-memory Python dictionaries

### Final Choice

**In-memory Python dictionaries**

### Why I Chose It

For this challenge, the main goal is to process events quickly and calculate metrics in real time. Since all events are generated from a limited set of video clips, I did not need long-term storage or complex database features.

Using PostgreSQL or SQLite would add additional setup, queries, and disk operations that were not necessary for the scope of the project.

Instead, I used Python dictionaries to store active sessions, visitor information, and aggregated metrics. Dictionary lookups are extremely fast and work well for real-time calculations.

This approach also keeps the project lightweight and makes deployment easier because there is no external database dependency.

If this system were deployed to dozens of stores in production, I would likely move the event storage to PostgreSQL and use a message queue for ingestion. However, for the challenge dataset and real-time dashboard requirements, in-memory storage was the simplest and most practical solution.
