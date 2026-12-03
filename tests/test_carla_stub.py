"""CarlaSim and the CARLA scenarios against a stub `carla` module (no server)."""

import sys

import pytest

from tests import fake_carla


@pytest.fixture(autouse=True)
def stub(monkeypatch):
    monkeypatch.setitem(sys.modules, "carla", fake_carla)


@pytest.mark.parametrize("scenario", ["S1", "S1M", "S2", "S5"])
def test_carla_episode(tmp_path, scenario):
    import autodrive.ledger as L
    from autodrive.config import ModelSpec
    from autodrive.runner import Episode, RunConfig
    from autodrive.sim.carla_sim import CarlaSim
    from tests.test_episode import ScriptedClient

    L.LEDGER = tmp_path / "ledger.csv"
    for track in ("text", "vision"):
        sim = CarlaSim(scenario)
        spec = ModelSpec(id="test/scripted", label="Scripted", track=track)
        r = Episode(sim, spec, RunConfig(scenario=scenario, seed=3, max_turns=40, budget_usd=1e9),
                    client=ScriptedClient(), out_dir=tmp_path / track).run()
        sim.close()
        assert r["turns"] > 0 and r["progress"] >= 0, r


def test_episode_state_does_not_leak_between_runs():
    """2026-12-03: a stale `overshot` flag ended every following run at t=0."""
    from autodrive.sim.carla_sim import CarlaSim

    sim = CarlaSim("S1")
    sim.reset(0)
    sim.overshot = True
    sim.out.off_route_s = 99.0
    assert sim.done()
    sim.reset(1)
    assert not sim.done()
    sim.close()
