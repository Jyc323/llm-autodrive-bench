"""Phase 0 smoke test: connect, load the map, spawn a car, drive 5 s, save both camera views.

    python scripts/smoke_carla.py [--map Town10HD_Opt]
Writes results/smoke_front.png and results/smoke_chase.png and prints versions and timings.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autodrive.contract import Motion  # noqa: E402
from autodrive.sim.carla_sim import CarlaSim, _rgb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    ap.add_argument("--scenario", default="S1")
    a = ap.parse_args()
    t0 = time.time()
    sim = CarlaSim(a.scenario, host=a.host, port=a.port, record=False)
    print("server", sim.client.get_server_version(), "client", sim.client.get_client_version())
    print("maps:", sorted(m.split("/")[-1] for m in sim.client.get_available_maps()))
    try:
        sim.reset(0)
        print(f"map {sim.map.name}, ego {sim.ego.type_id}, route {len(sim.route)} m, hints {sim.route_hints[:3]}  ({time.time()-t0:.1f}s)")
        sim.set_motion(Motion("straight", 0, 6.0, 10.0))
        t1 = time.time()
        sim.advance(5.0)
        print(f"5 s of sim in {time.time()-t1:.1f}s wall; speed {sim.speed():.1f} m/s, progress {sim.out.progress:.2f}")
        summary, jpg = sim.observe("vision")
        print("observe:", summary)
        print("scene:", sim.scene())
        out = Path("results"); out.mkdir(exist_ok=True)
        (out / "smoke_front.jpg").write_bytes(jpg)
        from PIL import Image
        if sim._chase_img is not None:
            Image.fromarray(_rgb(sim._chase_img)).save(out / "smoke_chase.png")
        print("saved results/smoke_front.jpg and results/smoke_chase.png")
    finally:
        sim.close()


if __name__ == "__main__":
    main()
