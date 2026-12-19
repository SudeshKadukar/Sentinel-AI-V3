import numpy as np

import pro


def test_zone_and_heatmap():
    rules = pro.Rules()
    person = {"label": "person", "box": [30, 20, 50, 70], "track_id": 1, "confidence": 0.9}
    zone = [0.2, 0.2, 0.8, 0.8]
    for _ in range(2):
        assert not rules.evaluate([person], 100, 100, zone)
    assert rules.evaluate([person], 100, 100, zone) == [("zone_entry", person)]
    assert not rules.evaluate([person], 100, 100, zone)
    assert rules.heat.sum() == 4


def test_pose():
    points = np.zeros((17, 3))
    points[:, 2] = 0.9
    points[[11, 12], 0] = 50
    assert pro.fall_candidate(points)
    points[[11, 12], 1] = 100
    assert not pro.fall_candidate(points)


def test_emergency_advisories(monkeypatch):
    now = [0]
    monkeypatch.setattr(pro.time, "monotonic", lambda: now[0])
    rules = pro.Rules()
    person = {
        "label": "person",
        "box": [30, 20, 50, 70],
        "track_id": 1,
        "confidence": 0.9,
        "fall_candidate": True,
    }
    events = []
    for second in range(33):
        now[0] = second
        events.extend(kind for kind, _ in rules.evaluate([person], 100, 100, None))

    assert {"possible_fall", "possible_injury", "prolonged_immobility"} <= set(events)


def test_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(pro, "ROOT", tmp_path)
    name = pro.evidence(np.zeros((32, 32, 3), dtype=np.uint8))
    assert (tmp_path / name).is_file()
