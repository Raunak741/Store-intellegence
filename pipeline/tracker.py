from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Dict
import threading
 
_global_lock = threading.Lock()
 
_STORE_ACTIVE_VISITORS: Dict[str, Dict[str, dict]] = {}
 
_STORE_EXITED_VISITORS: Dict[str, Dict[str, dict]] = {}
 
_STORE_VISITOR_COUNTERS: Dict[str, int] = {}


def _get_next_visitor_id(store_id: str) -> str:
    with _global_lock:
        _STORE_VISITOR_COUNTERS[store_id] = _STORE_VISITOR_COUNTERS.get(store_id, 0) + 1
        return f"VIS_{_STORE_VISITOR_COUNTERS[store_id]:06d}"


def reset_store(store_id: str):
    """Call this before reprocessing a store's video from scratch."""
    with _global_lock:
        _STORE_ACTIVE_VISITORS.pop(store_id, None)
        _STORE_EXITED_VISITORS.pop(store_id, None)
        _STORE_VISITOR_COUNTERS.pop(store_id, None)

 

@dataclass
class VisitorState:
    visitor_id: str
    track_id: int
    zone: str
    last_seen: datetime
    seq: int
    is_staff: bool
    dwell_start: datetime
    camera_id: str
    zone_dwell_emitted_at: Optional[datetime] = None
    last_box: Optional[list] = None


@dataclass
class ExitedVisitor:
    visitor_id: str
    last_exit_time: datetime
    last_zone: str
    seq: int
    camera_id: str
    last_box: Optional[list] = None

 

class VisitorTracker:
     

    def __init__(
        self,
        store_id: str,
        camera_id: str,
        exit_timeout_secs: int = 10,
        reentry_window_secs: int = 300,
        cross_camera_window_secs: int = 30,
    ):
        self.store_id = store_id
        self.camera_id = camera_id
        self.exit_timeout = timedelta(seconds=exit_timeout_secs)
        self.reentry_window = timedelta(seconds=reentry_window_secs)
        self.cross_camera_window = timedelta(seconds=cross_camera_window_secs)
 
        self.track_to_visitor: Dict[int, str] = {}
 
        self.active: Dict[str, VisitorState] = {}
 
        with _global_lock:
            _STORE_ACTIVE_VISITORS.setdefault(store_id, {})
            _STORE_EXITED_VISITORS.setdefault(store_id, {})
 

    def get_or_create_visitor(
        self,
        track_id: int,
        box: list,
        current_zone: str,
        current_time: datetime,
        is_staff: bool,
    ) -> tuple:
        
        if track_id in self.track_to_visitor:
            visitor_id = self.track_to_visitor[track_id]
            if visitor_id in self.active:
                self.active[visitor_id].last_seen = current_time
                self.active[visitor_id].last_box = box 
                with _global_lock:
                    if visitor_id in _STORE_ACTIVE_VISITORS[self.store_id]:
                        _STORE_ACTIVE_VISITORS[self.store_id][visitor_id]["last_seen"] = current_time
                        _STORE_ACTIVE_VISITORS[self.store_id][visitor_id]["last_box"] = box
                        _STORE_ACTIVE_VISITORS[self.store_id][visitor_id]["camera_id"] = self.camera_id
                return visitor_id, None
 
            self.track_to_visitor.pop(track_id, None)

        active_match = self._find_active_track_match(box, current_time)
        if active_match and not is_staff:
            visitor_id = active_match.visitor_id
            self._attach_active_visitor(visitor_id, track_id, box, current_time)
            return visitor_id, None
 
        reentry = self._find_reentry(box, current_time)
        if reentry and not is_staff:
            visitor_id = reentry.visitor_id
            self._restore_visitor(visitor_id, track_id, box, current_zone, current_time, reentry.seq)
            with _global_lock:
                _STORE_EXITED_VISITORS[self.store_id].pop(visitor_id, None)
            return visitor_id, "REENTRY"
 
        if not is_staff:
            cross_match = self._find_cross_camera_match(current_time)
            if cross_match:
                visitor_id = cross_match
                self.track_to_visitor[track_id] = visitor_id
                self.active[visitor_id] = VisitorState(
                    visitor_id=visitor_id,
                    track_id=track_id,
                    zone=current_zone,
                    last_seen=current_time,
                    seq=self._get_global_seq(visitor_id),
                    is_staff=False,
                    dwell_start=current_time,
                    camera_id=self.camera_id,
                    last_box=box,
                )
                with _global_lock:
                    _STORE_ACTIVE_VISITORS[self.store_id][visitor_id] = {
                        "last_seen": current_time,
                        "last_box": box,
                        "camera_id": self.camera_id,
                    } 
                return visitor_id, None
 
        visitor_id = _get_next_visitor_id(self.store_id)
        self.track_to_visitor[track_id] = visitor_id
        self.active[visitor_id] = VisitorState(
            visitor_id=visitor_id,
            track_id=track_id,
            zone=current_zone,
            last_seen=current_time,
            seq=1,
            is_staff=is_staff,
            dwell_start=current_time,
            camera_id=self.camera_id,
            last_box=box,
        )

        with _global_lock:
            _STORE_ACTIVE_VISITORS[self.store_id][visitor_id] = {
                "last_seen": current_time,
                "last_box": box,
                "camera_id": self.camera_id,
            }

        if is_staff:
            return visitor_id, None

        event_type = "BILLING_QUEUE_JOIN" if current_zone == "BILLING" else "ENTRY"
        return visitor_id, event_type

    def get_state(self, visitor_id: str) -> Optional[VisitorState]:
        return self.active.get(visitor_id)

    def increment_seq(self, visitor_id: str) -> int:
        if visitor_id in self.active:
            self.active[visitor_id].seq += 1
            return self.active[visitor_id].seq
        return 0

    def update_zone(self, visitor_id: str, new_zone: str, current_time: datetime):
        if visitor_id in self.active:
            s = self.active[visitor_id]
            s.zone = new_zone
            s.dwell_start = current_time
            s.zone_dwell_emitted_at = None

    def mark_dwell_emitted(self, visitor_id: str, current_time: datetime):
        if visitor_id in self.active:
            self.active[visitor_id].zone_dwell_emitted_at = current_time

    def collect_exits(
        self, current_frame_ids: set, current_time: datetime
    ) -> list:
        
        exits = []
        to_remove = []

        for vid, state in self.active.items():
            if vid not in current_frame_ids:
                absent = current_time - state.last_seen
                if absent >= self.exit_timeout:
                    exits.append(state)
                    to_remove.append(vid)

        for vid in to_remove:
            state = self.active.pop(vid)
            stale_track_ids = [
                tid for tid, mapped_vid in self.track_to_visitor.items()
                if mapped_vid == vid
            ]
            for tid in stale_track_ids:
                self.track_to_visitor.pop(tid, None)
            with _global_lock:
                _STORE_ACTIVE_VISITORS[self.store_id].pop(vid, None)
                if not state.is_staff:
                    _STORE_EXITED_VISITORS[self.store_id][vid] = ExitedVisitor(
                        visitor_id=vid,
                        last_exit_time=state.last_seen,
                        last_zone=state.zone,
                        seq=state.seq,
                        camera_id=self.camera_id,
                        last_box=state.last_box,
                    )
 
        with _global_lock:
            exited = _STORE_EXITED_VISITORS[self.store_id]
            stale = [
                vid for vid, ex in exited.items()
                if (current_time - ex.last_exit_time) > self.reentry_window
            ]
            for vid in stale:
                del exited[vid]

        return exits
 
    def _attach_active_visitor(
        self,
        visitor_id: str,
        track_id: int,
        box: list,
        current_time: datetime,
    ):
        self.track_to_visitor[track_id] = visitor_id
        state = self.active[visitor_id]
        state.track_id = track_id
        state.last_seen = current_time
        state.last_box = box
        with _global_lock:
            _STORE_ACTIVE_VISITORS[self.store_id][visitor_id] = {
                "last_seen": current_time,
                "last_box": box,
                "camera_id": self.camera_id,
            }

    def _find_active_track_match(
        self, new_box: list, current_time: datetime
    ) -> Optional[VisitorState]:
         
        best_match = None
        best_score = 0.0

        for state in self.active.values():
            if state.is_staff or state.camera_id != self.camera_id:
                continue
            if state.last_box is None or state.last_seen >= current_time:
                continue

            age = current_time - state.last_seen
            if age < timedelta(0) or age > self.exit_timeout:
                continue

            iou = _compute_iou(new_box, state.last_box)
            center_ratio = _center_distance_ratio(new_box, state.last_box)
            size_similarity = _box_size_similarity(new_box, state.last_box)

            if iou >= 0.2:
                score = iou + size_similarity
            elif center_ratio <= 1.4 and size_similarity >= 0.35:
                score = (1.4 - center_ratio) + size_similarity
            else:
                continue

            if score > best_score:
                best_score = score
                best_match = state

        return best_match

    def _restore_visitor(
        self, visitor_id: str, track_id: int, box: list,
        zone: str, current_time: datetime, prev_seq: int
    ):
        self.track_to_visitor[track_id] = visitor_id
        self.active[visitor_id] = VisitorState(
            visitor_id=visitor_id,
            track_id=track_id,
            zone=zone,
            last_seen=current_time,
            seq=prev_seq + 1,
            is_staff=False,
            dwell_start=current_time,
            camera_id=self.camera_id,
            last_box=box,
        )
        with _global_lock:
            _STORE_ACTIVE_VISITORS[self.store_id][visitor_id] = {
                "last_seen": current_time,
                "last_box": box,
                "camera_id": self.camera_id,
            }

    def _get_global_seq(self, visitor_id: str) -> int: 
        with _global_lock:
            exited = _STORE_EXITED_VISITORS[self.store_id].get(visitor_id)
            if exited:
                return exited.seq
        return 1

    def _find_reentry(self, new_box: list, current_time: datetime) -> Optional[ExitedVisitor]:
         
        best_match = None
        best_score = 0.0

        with _global_lock:
            exited = _STORE_EXITED_VISITORS.get(self.store_id, {})
            for vid, ex in exited.items(): 
                if ex.camera_id != self.camera_id:
                    continue
                age = current_time - ex.last_exit_time
                if age < timedelta(0) or age > self.reentry_window:
                    continue
                if ex.last_box is None:
                    continue
                iou = _compute_iou(new_box, ex.last_box)
                center_ratio = _center_distance_ratio(new_box, ex.last_box)
                size_similarity = _box_size_similarity(new_box, ex.last_box)

                if iou >= 0.15:
                    score = iou + size_similarity
                elif center_ratio <= 1.8 and size_similarity >= 0.3:
                    score = (1.8 - center_ratio) + size_similarity
                else:
                    continue

                if score > best_score:
                    best_score = score
                    best_match = ex

        return best_match

    def _find_cross_camera_match(self, current_time: datetime) -> Optional[str]:
        
        with _global_lock:
            active = _STORE_ACTIVE_VISITORS.get(self.store_id, {})
            for visitor_id, info in active.items():
                # Must be from a DIFFERENT camera
                if info.get("camera_id") == self.camera_id:
                    continue 
                last_seen = info.get("last_seen")
                if last_seen is None:
                    continue
                age = current_time - last_seen
                if timedelta(0) <= age <= self.cross_camera_window:
                    return visitor_id
        return None

 

def _compute_iou(box_a: list, box_b: list) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter == 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _box_center(box: list) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return (x1 + x2) / 2, (y1 + y2) / 2


def _box_area(box: list) -> float:
    x1, y1, x2, y2 = box
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _box_diagonal(box: list) -> float:
    x1, y1, x2, y2 = box
    width = max(0.0, x2 - x1)
    height = max(0.0, y2 - y1)
    return (width * width + height * height) ** 0.5


def _center_distance_ratio(box_a: list, box_b: list) -> float:
    ax, ay = _box_center(box_a)
    bx, by = _box_center(box_b)
    distance = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
    avg_diagonal = max((_box_diagonal(box_a) + _box_diagonal(box_b)) / 2, 1.0)
    return distance / avg_diagonal


def _box_size_similarity(box_a: list, box_b: list) -> float:
    area_a = _box_area(box_a)
    area_b = _box_area(box_b)
    larger = max(area_a, area_b)
    if larger <= 0:
        return 0.0
    return min(area_a, area_b) / larger
