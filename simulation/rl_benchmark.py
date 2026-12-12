"""Replay identical Smart Intersection demand through both rule-based controllers."""

import argparse
import hashlib
import json
from dataclasses import astuple

from simulation.rl_intersection import BASELINES, TRAFFIC, IntersectionEnv


def compare_baselines(traffic, seed, duration):
    environments = {
        controller: IntersectionEnv(traffic=traffic, duration=duration, controller=controller)
        for controller in BASELINES
    }
    for env in environments.values():
        env.reset(seed=seed)
    demand = environments[BASELINES[0]].demand
    if any(env.demand != demand for env in environments.values()):
        raise RuntimeError("Baseline controllers must receive identical arrivals")
    encoded = json.dumps([astuple(arrival) for arrival in demand], separators=(",", ":")).encode()
    return {
        "traffic": traffic,
        "seed": seed,
        "demand_sha256": hashlib.sha256(encoded).hexdigest(),
        "controllers": {controller: env.run_baseline() for controller, env in environments.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traffic", choices=TRAFFIC, nargs="+", default=["balanced"])
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--seconds", type=int, default=120, help="Simulation time per controller")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    results = [
        compare_baselines(traffic, seed, args.seconds)
        for traffic in args.traffic for seed in args.seeds
    ]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
