"""Replay seeded Smart Intersection scenarios and print crossing outcomes."""

import argparse
from contextlib import redirect_stdout
import os
import random

from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager


SCENARIOS = ((8, 2, 2026), (8, 2, 42), (12, 4, 42), (20, 16, 17))
MODES = ("assisted", "pure_v2v")


def run_simulation_run(density, speed, target_crossings=150, *, mode="pure_v2v", seed=2026):
    rng_state = random.getstate()
    random.seed(seed)
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(mode)
    dt = speed / 60
    max_ticks = 65_000

    try:
        with open(os.devnull, "w", encoding="utf-8") as quiet, redirect_stdout(quiet):
            for _ in range(max_ticks):
                if len(manager.vehicles) < density:
                    manager.spawn_vehicle()
                manager.update(dt)
                if manager.intersection.total_crossings_completed >= target_crossings:
                    break
    finally:
        random.setstate(rng_state)

    stats = manager.get_safety_stats()
    return {
        "safe_crossings": stats["total_safe_crossings"],
        "failed_crossings": stats["total_failed_crossings"],
        "collisions": stats["total_collisions"],
        "reached_target": manager.intersection.total_crossings_completed >= target_crossings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODES, help="Verify one mode only")
    parser.add_argument("--crossings", type=int, default=150, help="Target crossings per run")
    args = parser.parse_args()
    if args.crossings <= 0:
        parser.error("--crossings must be positive")

    print("| Mode | Density | Speed | Seed | Safe | Failed | Collision events | Target reached |")
    print("|---|---:|---:|---:|---:|---:|---:|---|")
    passed = True
    for mode in (args.mode,) if args.mode else MODES:
        for density, speed, seed in SCENARIOS:
            result = run_simulation_run(density, speed, args.crossings, mode=mode, seed=seed)
            safe = result["safe_crossings"]
            failed = result["failed_crossings"]
            collisions = result["collisions"]
            reached = result["reached_target"]
            passed &= reached and collisions == 0 and failed == 0
            print(f"| {mode} | {density} | {speed}x | {seed} | {safe} | {failed} | {collisions} | {'Yes' if reached else 'No'} |", flush=True)

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
