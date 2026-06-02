 

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional


@dataclass
class VisitorState:
    visitor_id: str
    track_id: int
    zone: str
    last_seen: datetime
    seq: int
    is_staff: bool
    dwell_start: datetime
    zone_dwell_emitted_at: Optional[datetime] = None
    # bounding box history for IOU matching on re-entry
    last_box: Optional[list] = None


@dataclass
class ExitedVisitor:
    visitor_id: str
    last_exit_time: datetime
    last_zone: str
    seq: int
    last_box: Optional[list] = None


class VisitorTracker:
     
    def __init__(
        self,
        exit_timeout_secs: int = 10,
        reentry_window_secs: int = 300,
        iou_threshold: float = 0.25,
    ):
        self.exit_timeout = timedelta(seconds=exit_timeout_secs)
        self.reentry_window = timedelta(seconds=reentry_window_secs)
        self.iou_threshold = iou_threshold
 
        self.active: dict[str, VisitorState] = {}
 
        self.track_to_visitor: dict[int, str] = {}
 
        self.exited: dict[str, ExitedVisitor] = {}
 
        self._visitor_counter = 0

     

    def get_or_create_visitor(
        self,
        track_id: int,
        box: list,
        current_zone: str,
        current_time: datetime,
        is_staff: bool,
    ) -> tuple[str, str]:
          
        if track_id in self.track_to_visitor:
            visitor_id = self.track_to_visitor[track_id]
            if visitor_id in self.active:
                self.active[visitor_id].last_seen = current_time
                self.active[visitor_id].last_box = box
            return visitor_id, None
 
        reentry_match = self._find_reentry_match(box, current_time)
        if reentry_match and not is_staff:
            visitor_id = reentry_match.visitor_id
            self.track_to_visitor[track_id] = visitor_id 
            self.active[visitor_id] = VisitorState(
                visitor_id=visitor_id,
                track_id=track_id,
                zone=current_zone,
                last_seen=current_time,
                seq=reentry_match.seq + 1,
                is_staff=False,
                dwell_start=current_time,
                last_box=box,
            )
            del self.exited[visitor_id]
            return visitor_id, "REENTRY"
 
        visitor_id = self._new_visitor_id()
        self.track_to_visitor[track_id] = visitor_id
        self.active[visitor_id] = VisitorState(
            visitor_id=visitor_id,
            track_id=track_id,
            zone=current_zone,
            last_seen=current_time,
            seq=1,
            is_staff=is_staff,
            dwell_start=current_time,
            last_box=box,
        )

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
            state = self.active[visitor_id]
            state.zone = new_zone
            state.dwell_start = current_time
            state.zone_dwell_emitted_at = None

    def mark_dwell_emitted(self, visitor_id: str, current_time: datetime):
        if visitor_id in self.active:
            self.active[visitor_id].zone_dwell_emitted_at = current_time

    def collect_exits(
        self, current_frame_ids: set[str], current_time: datetime
    ) -> list[VisitorState]:
         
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
            if not state.is_staff:
                self.exited[vid] = ExitedVisitor(
                    visitor_id=vid,
                    last_exit_time=state.last_seen,
                    last_zone=state.zone,
                    seq=state.seq,
                    last_box=state.last_box,
                )
 
        stale = [
            vid
            for vid, ex in self.exited.items()
            if (current_time - ex.last_exit_time) > self.reentry_window
        ]
        for vid in stale:
            del self.exited[vid]

        return exits
 

    def _new_visitor_id(self) -> str:
        self._visitor_counter += 1
        return f"VIS_{self._visitor_counter:06d}"

    def _find_reentry_match(
        self, new_box: list, current_time: datetime
    ) -> Optional[ExitedVisitor]:
         
        best_match = None
        best_iou = self.iou_threshold  # minimum to qualify

        for vid, exited in self.exited.items():
            if (current_time - exited.last_exit_time) > self.reentry_window:
                continue
            if exited.last_box is None:
                continue
            iou = _compute_iou(new_box, exited.last_box)
            if iou > best_iou:
                best_iou = iou
                best_match = exited

        return best_match

 

def _compute_iou(box_a: list, box_b: list) -> float:
    """
    Computes Intersection-over-Union for two axis-aligned bounding boxes.
    Each box is [x1, y1, x2, y2].
    """
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b

    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)

    inter_w = max(0.0, inter_x2 - inter_x1)
    inter_h = max(0.0, inter_y2 - inter_y1)
    intersection = inter_w * inter_h

    if intersection == 0:
        return 0.0

    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - intersection

    return intersection / union if union > 0 else 0.0