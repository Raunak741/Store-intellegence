from datetime import datetime, timedelta, timezone

from pipeline.tracker import VisitorTracker, reset_store


def test_new_track_id_reattaches_to_recent_active_visitor():
    store_id = "STORE_TRACKER_TEST"
    reset_store(store_id)
    tracker = VisitorTracker(store_id, "CAM_FLOOR_01", exit_timeout_secs=10)
    timestamp = datetime.now(timezone.utc)

    visitor_id, entry_event = tracker.get_or_create_visitor(
        track_id=1,
        box=[100, 100, 220, 360],
        current_zone="ZONE_CENTER",
        current_time=timestamp,
        is_staff=False,
    )

    reattached_id, reattach_event = tracker.get_or_create_visitor(
        track_id=9,
        box=[112, 108, 230, 366],
        current_zone="ZONE_CENTER",
        current_time=timestamp + timedelta(seconds=1),
        is_staff=False,
    )

    assert entry_event == "ENTRY"
    assert reattached_id == visitor_id
    assert reattach_event is None
