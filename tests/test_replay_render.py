"""replay_render against the stub carla: every preset renders frames into an mp4."""

import json
import sys

import pytest

from tests import fake_carla


@pytest.fixture(autouse=True)
def stub(monkeypatch):
    monkeypatch.setitem(sys.modules, "carla", fake_carla)


def test_presets_render(tmp_path, monkeypatch):
    sys.path.insert(0, "scripts")
    import replay_render as rr

    monkeypatch.setattr(rr, "RES", tmp_path)
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "outcome.json").write_text(json.dumps({"recorder_file": "x.log", "label": "Test"}))
    (run / "trace.jsonl").write_text(json.dumps({"kind": "model", "sim_t": 0.5, "message": {"content": "pedestrian ahead, stopping"}}) + "\n")
    rr.render(run, 0.0, 1.0, ["chase", "orbit", "crosswalk", "hood", "drone", "side", "low_chase"], 1080, 2.0, True, "localhost", 2000)
    vids = list((tmp_path / "renders").glob("*.mp4"))
    assert len(vids) == 7 and all(v.stat().st_size > 1000 for v in vids)
