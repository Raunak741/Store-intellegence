 

import sys
import os
 
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import cv2
import uuid
import requests
from datetime import datetime, timedelta, timezone
from ultralytics import YOLO
from pipeline.tracker import VisitorTracker
 
API_URL = "http://127.0.0.1:8000/events/ingest"
 
VIDEO_START_TIME = datetime(2026, 4, 10, 20, 9, 48, tzinfo=timezone.utc)
FPS = 15   
SAMPLE_EVERY_N_FRAMES = 15
 
MIN_CONFIDENCE = 0.4

 

def get_zone(camera_id: str, box: list, frame_w: int, frame_h: int) -> str:
    """
    Assign a named zone based on the camera and where the person is in the frame.

    CAM_BILLING_05  → always BILLING (entire frame is the billing counter area)
    CAM_ENTRY_01    → top half = ENTRY_ZONE (inside store), bottom = ENTRY_THRESHOLD (doorway)
    CAM_FLOOR_01    → 3 horizontal product zones: ZONE_LEFT, ZONE_CENTER, ZONE_RIGHT
    """
    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2

    if camera_id == "CAM_BILLING_05":
        return "BILLING"

    if camera_id == "CAM_ENTRY_01":
        return "ENTRY_ZONE" if cy < frame_h * 0.5 else "ENTRY_THRESHOLD"
 
    if cx < frame_w * 0.33:
        return "ZONE_LEFT"
    if cx < frame_w * 0.66:
        return "ZONE_CENTER"
    return "ZONE_RIGHT"

 

def check_is_staff(
    box: list,
    frame_w: int,
    frame_h: int,
    camera_id: str,
    confirmed_staff_tracks: set,
    track_id: int,
) -> bool:
    
    if track_id in confirmed_staff_tracks:
        return True

    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2

    if camera_id == "CAM_BILLING_05":
        return cx > frame_w * 0.70 and cy > frame_h * 0.55

    if camera_id == "CAM_ENTRY_01":
        return cx < frame_w * 0.08 or cx > frame_w * 0.92
 
    return False

 
def build_event(
    store_id: str,
    camera_id: str,
    visitor_id: str,
    event_type: str,
    timestamp: datetime,
    zone_id,
    dwell_ms: int,
    is_staff_flag: bool,
    conf: float,
    seq: int,
    queue_depth=None,
) -> dict:
    """Build a single event dict matching the StoreEvent schema exactly."""
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": camera_id,
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "zone_id": zone_id,
        "dwell_ms": dwell_ms,
        "is_staff": is_staff_flag,
        "confidence": round(conf, 2),
        "metadata": {
            "session_seq": seq,
            "queue_depth": queue_depth,
            "sku_zone": zone_id,
        },
    }

 

def process_video(video_path: str, store_id: str, camera_id: str):
    """
    Process a single video file end-to-end:
      1. Run YOLOv8 person detection + ByteTrack tracking
      2. Classify each track as staff or customer
      3. Assign zone based on bounding box position
      4. Emit structured events (ENTRY, EXIT, ZONE_ENTER, ZONE_DWELL, REENTRY, etc.)
      5. POST events to the Intelligence API in batches
    """
    print(f"\n[{camera_id}] Starting — video: {video_path}")
 
    model = YOLO("yolov8n.pt")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"[{camera_id}] ERROR: Cannot open video at '{video_path}'")
        print(f"[{camera_id}] Tip: use quotes around paths with spaces, e.g. \"videos/CAM 2.mp4\"")
        return

    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(f"[{camera_id}] Resolution: {frame_w}x{frame_h}, Total frames: {total_frames}")

    frame_count = 0
    events_sent = 0
 
    tracker = VisitorTracker(
        exit_timeout_secs=10,        
        reentry_window_secs=300,    
        iou_threshold=0.25,          
    )
 
    confirmed_staff_tracks: set[int] = set()

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        current_time = VIDEO_START_TIME + timedelta(seconds=frame_count / FPS)
 
        if frame_count % SAMPLE_EVERY_N_FRAMES != 0:
            continue
 
        results = model.track(frame, persist=True, verbose=False)[0]
        events_batch = []
        current_frame_visitor_ids: set[str] = set()
 
        if results.boxes is not None and results.boxes.id is not None:
            track_ids   = results.boxes.id.int().cpu().tolist()
            classes     = results.boxes.cls.int().cpu().tolist()
            boxes       = results.boxes.xyxy.cpu().tolist()
            confidences = results.boxes.conf.cpu().tolist()

            for track_id, cls, box, conf in zip(track_ids, classes, boxes, confidences):
               
                if cls != 0 or conf < MIN_CONFIDENCE:
                    continue
 
                staff_flag = check_is_staff(
                    box, frame_w, frame_h, camera_id, confirmed_staff_tracks, track_id
                )
                if staff_flag:
                    confirmed_staff_tracks.add(track_id)
 
                current_zone = get_zone(camera_id, box, frame_w, frame_h)
 
                visitor_id, entry_event_type = tracker.get_or_create_visitor(
                    track_id=track_id,
                    box=box,
                    current_zone=current_zone,
                    current_time=current_time,
                    is_staff=staff_flag,
                )
                current_frame_visitor_ids.add(visitor_id)

                state = tracker.get_state(visitor_id)
                if state is None:
                    continue
 
                if entry_event_type is not None and not staff_flag: 
                    zone_for_entry = None if entry_event_type == "ENTRY" else current_zone
                    events_batch.append(build_event(
                        store_id=store_id,
                        camera_id=camera_id,
                        visitor_id=visitor_id,
                        event_type=entry_event_type,
                        timestamp=current_time,
                        zone_id=zone_for_entry,
                        dwell_ms=0,
                        is_staff_flag=False,
                        conf=conf,
                        seq=state.seq,
                    ))
 
                elif not staff_flag and state.zone != current_zone: 
                    dwell_ms = int(
                        (current_time - state.dwell_start).total_seconds() * 1000
                    )
 
                    seq = tracker.increment_seq(visitor_id)
                    events_batch.append(build_event(
                        store_id=store_id,
                        camera_id=camera_id,
                        visitor_id=visitor_id,
                        event_type="ZONE_EXIT",
                        timestamp=current_time,
                        zone_id=state.zone,
                        dwell_ms=dwell_ms,
                        is_staff_flag=False,
                        conf=conf,
                        seq=seq,
                    ))
 
                    new_event_type = (
                        "BILLING_QUEUE_JOIN" if current_zone == "BILLING" else "ZONE_ENTER"
                    )
                    seq = tracker.increment_seq(visitor_id)
                    events_batch.append(build_event(
                        store_id=store_id,
                        camera_id=camera_id,
                        visitor_id=visitor_id,
                        event_type=new_event_type,
                        timestamp=current_time,
                        zone_id=current_zone,
                        dwell_ms=0,
                        is_staff_flag=False,
                        conf=conf,
                        seq=seq,
                    ))
 
                    tracker.update_zone(visitor_id, current_zone, current_time)
 
                elif not staff_flag:
                    dwell_so_far_secs = (
                        current_time - state.dwell_start
                    ).total_seconds()
                    last_dwell_emit = state.zone_dwell_emitted_at
                    secs_since_last_emit = (
                        (current_time - last_dwell_emit).total_seconds()
                        if last_dwell_emit else None
                    )
 
                    should_emit_dwell = (
                        dwell_so_far_secs >= 30
                        and (last_dwell_emit is None or secs_since_last_emit >= 30)
                    )
                    if should_emit_dwell:
                        seq = tracker.increment_seq(visitor_id)
                        tracker.mark_dwell_emitted(visitor_id, current_time)
                        events_batch.append(build_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="ZONE_DWELL",
                            timestamp=current_time,
                            zone_id=current_zone,
                            dwell_ms=int(dwell_so_far_secs * 1000),
                            is_staff_flag=False,
                            conf=conf,
                            seq=seq,
                        ))
 
        exited_states = tracker.collect_exits(current_frame_visitor_ids, current_time)
        for exited_state in exited_states:
            if not exited_state.is_staff:
                exit_seq = exited_state.seq + 1
                events_batch.append(build_event(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=exited_state.visitor_id,
                    event_type="EXIT",
                    timestamp=exited_state.last_seen,
                    zone_id=None,
                    dwell_ms=0,
                    is_staff_flag=False,
                    conf=1.0,
                    seq=exit_seq,
                ))
 
        if results.boxes is not None:
            annotated = results.plot()
            display = cv2.resize(annotated, (960, 540))
            cv2.imshow(f"Apex Retail — {camera_id}", display)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                print(f"\n[{camera_id}] Stopped by user (Q key).")
                break
 
        if events_batch:
            try:
                resp = requests.post(API_URL, json=events_batch, timeout=5)
                if resp.status_code == 200:
                    events_sent += len(events_batch)
                else:
                    print(f"[{camera_id}] API warning {resp.status_code}: {resp.text[:120]}")
            except requests.exceptions.ConnectionError:
                print(f"[{camera_id}] API not reachable at {API_URL} — is the server running?")
            except Exception as e:
                print(f"[{camera_id}] API error: {e}")

    cap.release()
    cv2.destroyAllWindows()
    print(f"[{camera_id}] Done. Frames read: {frame_count}, Events sent: {events_sent}")

 

if __name__ == "__main__": 
    default_configs = [
        ("videos/CAM 1.mp4", "STORE_BLR_001", "CAM_ENTRY_01"),
        ("videos/CAM 2.mp4", "STORE_BLR_002", "CAM_FLOOR_02"),
        ("videos/CAM 3.mp4", "STORE_BLR_003", "CAM_BILLING_03"),
        ("videos/CAM 4.mp4", "STORE_BLR_004", "CAM_BILLING_04"),
        ("videos/CAM 5.mp4", "STORE_BLR_005", "CAM_BILLING_05"),
    ]

    if len(sys.argv) == 4: 
        process_video(sys.argv[1], sys.argv[2], sys.argv[3])

    elif len(sys.argv) == 3: 
        process_video(sys.argv[1], sys.argv[2], "CAM_BILLING_05")

    elif len(sys.argv) == 2: 
        process_video(sys.argv[1], "STORE_BLR_002", "CAM_BILLING_05")

    else: 
        print("No arguments given — running all default camera configs.\n")
        for vpath, store, cam in default_configs:
            process_video(vpath, store, cam)