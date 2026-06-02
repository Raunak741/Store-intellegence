"""
detect.py — Main detection + tracking pipeline

Processes CCTV video clips using YOLOv8, emits structured events to the API.

Supports all 3 camera angles:
  CAM_ENTRY_01    — entry/exit threshold counting
  CAM_FLOOR_01    — main floor zone dwell tracking
  CAM_BILLING_05  — billing queue depth tracking

Usage (run from project root):
  python pipeline/detect.py
  python pipeline/detect.py "videos/CAM 2.mp4" STORE_BLR_002 CAM_BILLING_05
  python pipeline/detect.py videos/entry.mp4 STORE_BLR_002 CAM_ENTRY_01
"""

import sys
import os

# ── Critical: insert project root into sys.path BEFORE any local imports.
# This makes `from pipeline.tracker import ...` work whether you run:
#   python pipeline/detect.py          (direct)
#   python -m pipeline.detect          (module)
#   from inside Docker or venv
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import cv2
import uuid
import requests
from datetime import datetime, timedelta, timezone
from ultralytics import YOLO
from pipeline.tracker import VisitorTracker

# ── Config ─────────────────────────────────────────────────────────────────────
API_URL = "http://127.0.0.1:8000/events/ingest"

# Base timestamp aligned with the video canvas timestamp layer.
# All frame-derived timestamps are offsets from this.
VIDEO_START_TIME = datetime(2026, 4, 10, 20, 9, 48, tzinfo=timezone.utc)
FPS = 15  # source footage is 15fps

# Process 1 frame per second (every 15th frame at 15fps).
# This is enough for walking-speed tracking and reduces CPU load.
SAMPLE_EVERY_N_FRAMES = 15

# Minimum YOLO detection confidence to accept
MIN_CONFIDENCE = 0.4


# ── Zone assignment ─────────────────────────────────────────────────────────────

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

    # CAM_FLOOR_01 — divide frame into 3 horizontal zones
    if cx < frame_w * 0.33:
        return "ZONE_LEFT"
    if cx < frame_w * 0.66:
        return "ZONE_CENTER"
    return "ZONE_RIGHT"


# ── Staff detection ─────────────────────────────────────────────────────────────

def check_is_staff(
    box: list,
    frame_w: int,
    frame_h: int,
    camera_id: str,
    confirmed_staff_tracks: set,
    track_id: int,
) -> bool:
    """
    Determine if a detected person is store staff.

    Rules (position-based heuristic — calibrated per camera):

    CAM_BILLING_05:
        Staff stand BEHIND the counter (right 30% of frame, lower 55%).
        Customers queue from centre-left toward the counter.
        Original code had: center_x < 0.55 OR y1 < 450 — this flagged
        most of the frame as staff. Fixed to a much tighter counter region.

    CAM_ENTRY_01:
        Staff greet/monitor at extreme left or right door edges (<8% or >92%).

    CAM_FLOOR_01:
        Cannot reliably classify from position alone.
        Only mark staff if the track_id was already confirmed on another camera.

    Once a track_id is in confirmed_staff_tracks it stays staff for the session.
    """
    if track_id in confirmed_staff_tracks:
        return True

    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2

    if camera_id == "CAM_BILLING_05":
        return cx > frame_w * 0.70 and cy > frame_h * 0.55

    if camera_id == "CAM_ENTRY_01":
        return cx < frame_w * 0.08 or cx > frame_w * 0.92

    # CAM_FLOOR_01 — only confirmed staff from other cameras
    return False


# ── Event builder ───────────────────────────────────────────────────────────────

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


# ── Core processing loop ────────────────────────────────────────────────────────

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

    # Load model — will auto-download yolov8n.pt if not present locally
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

    # VisitorTracker handles: visitor_id assignment, REENTRY detection, EXIT timing
    tracker = VisitorTracker(
        exit_timeout_secs=10,       # mark EXIT after 10s absent from frame
        reentry_window_secs=300,    # watch for re-entry for 5 minutes after EXIT
        iou_threshold=0.25,         # IOU threshold for re-entry bounding box match
    )

    # Set of track_ids permanently classified as staff this session
    confirmed_staff_tracks: set[int] = set()

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        current_time = VIDEO_START_TIME + timedelta(seconds=frame_count / FPS)

        # Skip frames — only process every Nth frame (1fps at 15fps source)
        if frame_count % SAMPLE_EVERY_N_FRAMES != 0:
            continue

        # Run YOLO tracking — persist=True keeps track IDs stable across frames
        results = model.track(frame, persist=True, verbose=False)[0]
        events_batch = []
        current_frame_visitor_ids: set[str] = set()

        # ── Process each detected person in this frame ──────────────────────
        if results.boxes is not None and results.boxes.id is not None:
            track_ids   = results.boxes.id.int().cpu().tolist()
            classes     = results.boxes.cls.int().cpu().tolist()
            boxes       = results.boxes.xyxy.cpu().tolist()
            confidences = results.boxes.conf.cpu().tolist()

            for track_id, cls, box, conf in zip(track_ids, classes, boxes, confidences):
                # Only process person class (class 0) above confidence threshold
                if cls != 0 or conf < MIN_CONFIDENCE:
                    continue

                # ── Staff classification ─────────────────────────────────────
                staff_flag = check_is_staff(
                    box, frame_w, frame_h, camera_id, confirmed_staff_tracks, track_id
                )
                if staff_flag:
                    confirmed_staff_tracks.add(track_id)

                # ── Zone assignment ──────────────────────────────────────────
                current_zone = get_zone(camera_id, box, frame_w, frame_h)

                # ── Get or create visitor session via tracker ────────────────
                # Returns (visitor_id, event_type_to_emit_or_None)
                # Handles: new visitor → ENTRY, re-entry → REENTRY, known → None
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

                # ── Case 1: New visitor or re-entry ─────────────────────────
                if entry_event_type is not None and not staff_flag:
                    # ENTRY has no zone_id; BILLING_QUEUE_JOIN and REENTRY do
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

                # ── Case 2: Zone change ──────────────────────────────────────
                elif not staff_flag and state.zone != current_zone:
                    # How long were they in the old zone?
                    dwell_ms = int(
                        (current_time - state.dwell_start).total_seconds() * 1000
                    )

                    # Emit ZONE_EXIT from old zone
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

                    # Emit ZONE_ENTER or BILLING_QUEUE_JOIN for new zone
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

                    # Update tracker state for this visitor
                    tracker.update_zone(visitor_id, current_zone, current_time)

                # ── Case 3: Same zone — check for ZONE_DWELL ────────────────
                elif not staff_flag:
                    dwell_so_far_secs = (
                        current_time - state.dwell_start
                    ).total_seconds()
                    last_dwell_emit = state.zone_dwell_emitted_at
                    secs_since_last_emit = (
                        (current_time - last_dwell_emit).total_seconds()
                        if last_dwell_emit else None
                    )

                    # Emit ZONE_DWELL every 30 continuous seconds in the same zone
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

        # ── EXIT events for visitors who disappeared from frame ──────────────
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

        # ── Show annotated frame ─────────────────────────────────────────────
        # Only annotate/display if results exist (avoids crash on empty frames)
        if results.boxes is not None:
            annotated = results.plot()
            display = cv2.resize(annotated, (960, 540))
            cv2.imshow(f"Apex Retail — {camera_id}", display)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                print(f"\n[{camera_id}] Stopped by user (Q key).")
                break

        # ── POST batch to API ────────────────────────────────────────────────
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


# ── Entry point ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Default video configs — update these paths to match your actual video files
    default_configs = [
        ("videos/CAM 1.mp4",   "STORE_BLR_002", "CAM_ENTRY_01"),
        ("videos/CAM 2.mp4",   "STORE_BLR_002", "CAM_FLOOR_01"),
        ("videos/CAM 5.mp4", "STORE_BLR_002", "CAM_BILLING_05"),
    ]

    if len(sys.argv) == 4:
        # python pipeline/detect.py "videos/CAM 2.mp4" STORE_BLR_002 CAM_BILLING_05
        process_video(sys.argv[1], sys.argv[2], sys.argv[3])

    elif len(sys.argv) == 3:
        # python pipeline/detect.py "videos/CAM 2.mp4" STORE_BLR_002
        process_video(sys.argv[1], sys.argv[2], "CAM_BILLING_05")

    elif len(sys.argv) == 2:
        # python pipeline/detect.py "videos/CAM 2.mp4"
        process_video(sys.argv[1], "STORE_BLR_002", "CAM_BILLING_05")

    else:
        # python pipeline/detect.py  — runs all 3 cameras in sequence
        print("No arguments given — running all default camera configs.\n")
        for vpath, store, cam in default_configs:
            process_video(vpath, store, cam)