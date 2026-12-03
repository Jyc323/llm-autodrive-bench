"""find_clips pedestrian timing and the red-light audit classifier."""

import sys

sys.path.insert(0, "scripts")


def test_ped_moment_prefers_spoken_stop_over_final_stop():
    import find_clips as fc
    ev = [
        {"kind": "tool", "name": "set_motion", "sim_t": 1.0, "args": {"speed_mps": 5, "reason": "watch for pedestrians"}, "debug": {"route_idx": 5}},
        {"kind": "tool", "name": "stop_now", "sim_t": 6.0, "args": {"reason": "Pedestrian in my lane"}, "debug": {"route_idx": 26}},
        {"kind": "tool", "name": "stop_now", "sim_t": 20.0, "args": {"reason": "Arrived at destination"}, "debug": {"route_idx": 74}},
    ]
    assert fc.ped_moment(ev) == (6.0, "said")


def test_ped_moment_falls_back_to_position_not_half_time():
    import find_clips as fc
    ev = [{"kind": "tool", "name": "set_motion", "sim_t": t, "args": {"speed_mps": 4, "reason": "go"}, "debug": {"route_idx": i}}
          for t, i in [(1, 3), (30, 18), (60, 25), (130, 74)]]
    assert fc.ped_moment(ev) == (60, "near")


def test_red_light_audit():
    import audit_red_lights as ar
    ev = {"t": 5.0}
    braked = [(5.0, 20, "Red"), (6.0, 22, "Red"), (7.0, 22, "Red"), (8.0, 22, "Green"), (9.0, 30, None)]
    assert ar.classify(ev, braked) == "stopped"
    ran = [(5.0, 20, "Red"), (6.0, 26, None), (7.0, 32, None)]
    assert ar.classify(ev, ran) == "ran"
    crept = [(5.0, 20, "Red"), (6.0, 22, "Red"), (7.0, 22, "Red"), (8.0, 23, "Red"), (9.0, 27, None)]
    assert ar.classify(ev, crept) == "stopped_ran"
