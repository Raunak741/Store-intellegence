import cv2
import uuid
import requests
from datetime import datetime, UTC
from ultralytics import YOLO

API_URL = "http://127.0.0.1:8000/events/ingest"

def process_real_video(video_path: str, store_id: str):
    print("Loading YOLOv8 Tracking Engine...")
    model = YOLO("yolov8n.pt") 
    
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"Error: Could not open video file at {video_path}")
        return

    frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_count = 0
    
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
            
        frame_count += 1
        
        # Sample every 30 frames (1 second of video)
        if frame_count % 30 == 0:
            # CHANGED: Using model.track with persist=True enables permanent object tracking IDs
            results = model.track(frame, persist=True, verbose=False)[0]
            events_batch = []
            
            if results.boxes and results.boxes.id is not None:
                track_ids = results.boxes.id.int().cpu().tolist()
                classes = results.boxes.cls.int().cpu().tolist()
                boxes = results.boxes.xyxy.cpu().tolist()
                confidences = results.boxes.conf.cpu().tolist()
                
                for track_id, cls, box, conf in zip(track_ids, classes, boxes, confidences):
                    if cls == 0 and conf > 0.4:  # Verify it's a person
                        x1, y1, x2, y2 = box
                        center_x = (x1 + x2) / 2
                        
                        if center_x > (frame_width * 0.7):
                            zone = "BILLING"
                            is_staff = True if y1 < 300 else False
                        else:
                            zone = "MAIN_FLOOR"
                            is_staff = False
                        
                        event = {
                            "event_id": str(uuid.uuid4()),
                            "store_id": store_id,
                            "camera_id": "CAM_MAIN_01",
                            "visitor_id": f"CUSTOMER_ID_{track_id}",  # FIXED: Uses tracking ID
                            "event_type": "ZONE_ENTER",
                            "timestamp": datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ'), # FIXED: Live time
                            "zone_id": zone,
                            "dwell_ms": 1000,
                            "is_staff": is_staff,
                            "confidence": round(conf, 2),
                            "metadata": {
                                "sku_zone": "COSMETICS",
                                "session_seq": frame_count // 30
                            }
                        }
                        events_batch.append(event)
            
            if events_batch:
                try:
                    requests.post(API_URL, json=events_batch)
                except Exception:
                    pass
                    
        cv2.imshow("Apex Retail Vision Feed - Tracking Active", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()
    print("Processing complete.")

if __name__ == "__main__":
    process_real_video("data/test_footage.mp4", "STORE_BLR_002")