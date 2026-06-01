# Architectural Component Strategic Choices Log

## 1. Computer Vision Object Detection & Tracking Selection
* **Options Evaluated**: YOLOv8 alongside ByteTrack, RT-DETR with DeepSORT, and standard MediaPipe tracking layers.
* **AI Model Suggestion**: The AI suggested using YOLOv8 combined with ByteTrack for high-volume edge deployments. It highlighted that YOLOv8 handles occlusion well during crowded store periods, while ByteTrack preserves object IDs effectively by assigning bounding boxes based on tracklet motion prediction scores.
* **Final Implementation Choice**: We deployed YOLOv8 integrated with ByteTrack. This choice strikes the best balance between accurate multi-person tracking and low computation times, enabling reliable counting during group entries and handling partial display obstructions smoothly.

## 2. Event Payload Schema Layout Strategy
* **Options Evaluated**: Comprehensive coordinate history logs versus localized discrete state-change indicators.
* **AI Model Suggestion**: The AI proposed a streamlined, state-change event model that emits lightweight, actionable objects (e.g., `ZONE_ENTER` and `ZONE_DWELL`) only when predefined operational conditions are met.
* **Final Implementation Choice**: We chose the lightweight event schema strategy. Transmitting minimal transactional payloads reduces network strain across multiple store locations, while easily supporting historical funnel step computations and heatmap intensity mappings.

## 3. Backend Platform Core Framework Architecture
* **Options Evaluated**: FastAPI (Python), Express.js (Node.js), and Gin (Go).
* **AI Model Suggestion**: The AI recommended FastAPI, citing native Pydantic data validation and fast ASGI asynchronous concurrency management.
* **Final Implementation Choice**: We built the system using FastAPI. Its automatic OpenAPI schema documentation simplifies pipeline integration, and its native handling of concurrent requests ensures stable performance when processing high-velocity tracking events.