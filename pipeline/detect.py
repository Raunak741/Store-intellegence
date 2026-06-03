import sys
import os

# Fix import resolution — must be before any local imports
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
RESET_API_URL_TEMPLATE = "http://127.0.0.1:8000/stores/{store_id}/events"

# Video base timestamp — all frame timestamps are offsets from this
VIDEO_START_TIME = datetime(2026, 4, 10, 20, 9, 48, tzinfo=timezone.utc)
FPS = 15

# Sample every Nth frame. 15 = 1fps at 15fps source.
# Lower = more accurate but slower. Don't go below 5 (3fps).
SAMPLE_EVERY_N_FRAMES = 15

# Minimum YOLO confidence to accept a detection
MIN_CONFIDENCE = 0.4


# ── Zone assignment ─────────────────────────────────────────────────────────────

def get_zone(camera_id: str, box: list, frame_w: int, frame_h: int) -> str:
    """
    Assign a zone name based on which camera and where in the frame the
    person's bounding box is located.
    """
    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2

    if camera_id == "CAM_BILLING_05":
        return "BILLING"

    if camera_id == "CAM_ENTRY_01":
        # Top half = inside store, bottom half = at doorway
        return "ENTRY_ZONE" if cy < frame_h * 0.5 else "ENTRY_THRESHOLD"

    # CAM_FLOOR_01 — 3 horizontal product zones
    if cx < frame_w * 0.33:
        return "ZONE_LEFT"
    if cx < frame_w * 0.66:
        return "ZONE_CENTER"
    return "ZONE_RIGHT"


# ── Staff classification ─────────────────────────────────────────────────────────

def check_is_staff(
    box: list,
    frame_w: int,
    frame_h: int,
    camera_id: str,
    confirmed_staff_tracks: set,
    track_id: int,
) -> bool:
    """
    Returns True if this detection is store staff.

    CAM_BILLING_05: staff are behind the counter (right 30%, lower 45%)
    CAM_ENTRY_01:   staff at extreme door edges (<8% or >92% of width)
    CAM_FLOOR_01:   only staff confirmed on other cameras

    Once a track_id is confirmed as staff it stays staff for the session.
    The original bug was: center_x < 0.55 OR y1 < 450 — this marked
    most of the frame as staff. Fixed to counter region only.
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

def reset_store_events(store_id: str):
    """Clear API events for a clean demo/reprocessing run."""
    url = RESET_API_URL_TEMPLATE.format(store_id=store_id)
    try:
        resp = requests.delete(url, timeout=5)
        if resp.status_code == 200:
            deleted = resp.json().get("deleted", 0)
            print(f"[{store_id}] Reset API event store ({deleted} old events removed).")
        else:
            print(f"[{store_id}] Reset API {resp.status_code}: {resp.text[:120]}")
    except requests.exceptions.ConnectionError:
        print(f"[{store_id}] Cannot reset API at {url} - is the server running?")
    except Exception as e:
        print(f"[{store_id}] Reset API error: {e}")


def process_video(video_path: str, store_id: str, camera_id: str):
    """
    Process one video file for one camera.
    The VisitorTracker instance for this camera uses the global registry
    (keyed by store_id) so visitor_ids are consistent across all cameras
    for the same store.
    """
    print(f"\n[{camera_id}] Opening: {video_path}")

    model = YOLO("yolov8n.pt")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"[{camera_id}] ERROR: Cannot open '{video_path}'")
        print(f"         Check the path is correct and the file exists.")
        return

    frame_w  = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h  = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_f  = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total_f / FPS
    print(f"[{camera_id}] {frame_w}x{frame_h} | {total_f} frames | {duration:.0f}s")

    frame_count = 0
    events_sent = 0
    visitors_seen: set = set()

    # KEY FIX: pass store_id AND camera_id to tracker
    # This enables global visitor_id registry and cross-camera deduplication
    tracker = VisitorTracker(
        store_id=store_id,
        camera_id=camera_id,
        exit_timeout_secs=10,
        reentry_window_secs=300,
        cross_camera_window_secs=30,
    )
    confirmed_staff_tracks: set = set()

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        current_time = VIDEO_START_TIME + timedelta(seconds=frame_count / FPS)

        # Only process every Nth frame
        if frame_count % SAMPLE_EVERY_N_FRAMES != 0:
            continue

        results = model.track(frame, persist=True, verbose=False)[0]
        events_batch = []
        current_frame_visitor_ids: set = set()

        # ── Per-detection processing ─────────────────────────────────────────
        if results.boxes is not None and results.boxes.id is not None:
            track_ids   = results.boxes.id.int().cpu().tolist()
            classes     = results.boxes.cls.int().cpu().tolist()
            boxes       = results.boxes.xyxy.cpu().tolist()
            confidences = results.boxes.conf.cpu().tolist()

            for track_id, cls, box, conf in zip(track_ids, classes, boxes, confidences):
                if cls != 0 or conf < MIN_CONFIDENCE:
                    continue  # only accept person class above threshold

                # Classify staff
                staff_flag = check_is_staff(
                    box, frame_w, frame_h, camera_id,
                    confirmed_staff_tracks, track_id
                )
                if staff_flag:
                    confirmed_staff_tracks.add(track_id)

                current_zone = get_zone(camera_id, box, frame_w, frame_h)

                # Get visitor_id — globally unique across all cameras in store
                visitor_id, entry_event = tracker.get_or_create_visitor(
                    track_id=track_id,
                    box=box,
                    current_zone=current_zone,
                    current_time=current_time,
                    is_staff=staff_flag,
                )
                current_frame_visitor_ids.add(visitor_id)
                if not staff_flag:
                    visitors_seen.add(visitor_id)

                state = tracker.get_state(visitor_id)
                if state is None:
                    continue

                # ── New visitor / re-entry event ─────────────────────────────
                if entry_event is not None and not staff_flag:
                    # ENTRY has no zone; BILLING_QUEUE_JOIN and REENTRY have zone
                    zone_for_entry = None if entry_event == "ENTRY" else current_zone
                    events_batch.append(build_event(
                        store_id=store_id,
                        camera_id=camera_id,
                        visitor_id=visitor_id,
                        event_type=entry_event,
                        timestamp=current_time,
                        zone_id=zone_for_entry,
                        dwell_ms=0,
                        is_staff_flag=False,
                        conf=conf,
                        seq=state.seq,
                    ))

                # ── Zone change ───────────────────────────────────────────────
                elif not staff_flag and state.zone != current_zone:
                    dwell_ms = int(
                        (current_time - state.dwell_start).total_seconds() * 1000
                    )
                    # ZONE_EXIT from old zone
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
                    # ZONE_ENTER / BILLING_QUEUE_JOIN for new zone
                    new_event = (
                        "BILLING_QUEUE_JOIN" if current_zone == "BILLING" else "ZONE_ENTER"
                    )
                    seq = tracker.increment_seq(visitor_id)
                    events_batch.append(build_event(
                        store_id=store_id,
                        camera_id=camera_id,
                        visitor_id=visitor_id,
                        event_type=new_event,
                        timestamp=current_time,
                        zone_id=current_zone,
                        dwell_ms=0,
                        is_staff_flag=False,
                        conf=conf,
                        seq=seq,
                    ))
                    tracker.update_zone(visitor_id, current_zone, current_time)

                # ── ZONE_DWELL — emit every 30 continuous seconds ─────────────
                elif not staff_flag:
                    dwell_secs = (current_time - state.dwell_start).total_seconds()
                    last_emit  = state.zone_dwell_emitted_at
                    since_last = (
                        (current_time - last_emit).total_seconds() if last_emit else None
                    )
                    if dwell_secs >= 30 and (last_emit is None or since_last >= 30):
                        seq = tracker.increment_seq(visitor_id)
                        tracker.mark_dwell_emitted(visitor_id, current_time)
                        events_batch.append(build_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="ZONE_DWELL",
                            timestamp=current_time,
                            zone_id=current_zone,
                            dwell_ms=int(dwell_secs * 1000),
                            is_staff_flag=False,
                            conf=conf,
                            seq=seq,
                        ))

        # ── EXIT events for lost tracks ───────────────────────────────────────
        exited = tracker.collect_exits(current_frame_visitor_ids, current_time)
        for es in exited:
            if not es.is_staff:
                events_batch.append(build_event(
                    store_id=store_id,
                    camera_id=camera_id,
                    visitor_id=es.visitor_id,
                    event_type="EXIT",
                    timestamp=es.last_seen,
                    zone_id=None,
                    dwell_ms=0,
                    is_staff_flag=False,
                    conf=1.0,
                    seq=es.seq + 1,
                ))
 
        if results.boxes is not None:
            annotated = results.plot()
            display   = cv2.resize(annotated, (960, 540))
            cv2.imshow(f"Apex — {camera_id}", display)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                print(f"\n[{camera_id}] Stopped by user.")
                break
 
        if events_batch:
            try:
                resp = requests.post(API_URL, json=events_batch, timeout=5)
                if resp.status_code == 200:
                    events_sent += len(events_batch)
                else:
                    print(f"[{camera_id}] API {resp.status_code}: {resp.text[:120]}")
            except requests.exceptions.ConnectionError:
                print(f"[{camera_id}] Cannot reach API at {API_URL} — is the server running?")
            except Exception as e:
                print(f"[{camera_id}] API error: {e}")

    cap.release()
    cv2.destroyAllWindows()
    print(
        f"[{camera_id}] Done — "
        f"frames: {frame_count} | "
        f"unique visitors seen: {len(visitors_seen)} | "
        f"events sent to API: {events_sent}"
    )

 

if __name__ == "__main__":
    # Default configs — edit video paths to match your actual files
    # If your video is "CAM 2.mp4" (with space), pass it in quotes:
    #   python pipeline/detect.py "videos/CAM 2.mp4" STORE_BLR_002 CAM_BILLING_05
    default_configs = [
        ("videos/CAM 1.mp4",   "STORE_BLR_002", "CAM_ENTRY_01"),
        ("videos/CAM 2.mp4",   "STORE_BLR_002", "CAM_FLOOR_01"),
    ]

    args = sys.argv[1:]
    reset_before_run = "--reset" in args
    args = [arg for arg in args if arg != "--reset"]

    if len(args) == 3:
        video_path, store_id, camera_id = args
        if reset_before_run:
            reset_store_events(store_id)
        process_video(video_path, store_id, camera_id)
    elif len(args) == 2:
        video_path, store_id = args
        if reset_before_run:
            reset_store_events(store_id)
        process_video(video_path, store_id, "CAM_BILLING_05")
    elif len(args) == 1:
        video_path = args[0]
        store_id = "STORE_BLR_002"
        if reset_before_run:
            reset_store_events(store_id)
        process_video(video_path, store_id, "CAM_BILLING_05")
    elif len(args) == 0:
        print("Running all default camera configs in sequence...\n")
        for store_id in sorted({store for _, store, _ in default_configs}):
            reset_store_events(store_id)
        for vpath, store, cam in default_configs:
            process_video(vpath, store, cam)
    else:
        print(
            "Usage: python pipeline/detect.py [--reset] "
            "<video_path> [store_id] [camera_id]"
        )
        sys.exit(1)
