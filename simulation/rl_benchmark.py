"""Replay identical Smart Intersection demand through the baselines and an optional PPO policy."""

import argparse
import hashlib
import json
from dataclasses import astuple

from simulation.rl_intersection import ACTIONS, BASELINES, DIRECTIONS, TRAFFIC, IntersectionEnv


def _run_policy(env, policy, observation, info):
    decisions = {
        "opportunities": 0,
        "waits_with_opportunity": 0,
        "pair_opportunities": 0,
        "pairs_requested": 0,
        "opportunities_by_direction": dict.fromkeys(DIRECTIONS, 0),
        "requests_by_direction": dict.fromkeys(DIRECTIONS, 0),
    }
    while True:
        mask = info["action_mask"]
        action = policy.action(observation, mask)
        directions = ACTIONS[action]
        opportunity = any(mask[1:])
        decisions["opportunities"] += opportunity
        decisions["waits_with_opportunity"] += opportunity and not directions
        decisions["pair_opportunities"] += any(valid and len(lanes) == 2 for lanes, valid in zip(ACTIONS, mask))
        decisions["pairs_requested"] += len(directions) == 2
        for lane, valid in zip(ACTIONS[1:1 + len(DIRECTIONS)], mask[1:]):
            decisions["opportunities_by_direction"][lane[0]] += valid
        for direction in directions:
            decisions["requests_by_direction"][direction] += 1
        observation, _, terminated, truncated, info = env.step(action)
        if terminated or truncated:
            return {**env.metrics(), "admission_decisions": decisions}


def compare_baselines(traffic, seed, duration, *, policy=None):
    environments = {
        controller: IntersectionEnv(traffic=traffic, duration=duration, controller=controller)
        for controller in BASELINES
    }
    if policy is not None:
        environments["ppo"] = IntersectionEnv(traffic=traffic, duration=duration)
    policy_start = None
    for controller, env in environments.items():
        start = env.reset(seed=seed)
        if controller == "ppo":
            policy_start = start
    demand = environments[BASELINES[0]].demand
    if any(env.demand != demand for env in environments.values()):
        raise RuntimeError("Controllers must receive identical arrivals")
    encoded = json.dumps([astuple(arrival) for arrival in demand], separators=(",", ":")).encode()
    metrics = {controller: environments[controller].run_baseline() for controller in BASELINES}
    if policy is not None:
        metrics["ppo"] = _run_policy(environments["ppo"], policy, *policy_start)
    return {
        "traffic": traffic,
        "seed": seed,
        "demand_sha256": hashlib.sha256(encoded).hexdigest(),
        "controllers": metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traffic", choices=TRAFFIC, nargs="+", default=["balanced"])
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--seconds", type=int, default=120, help="Simulation time per controller")
    parser.add_argument("--model", help="Evaluate a saved masked PPO checkpoint alongside the baselines")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    policy = None
    if args.model:
        try:
            from simulation.rl_ppo import TRAIN_SEEDS, MaskedPolicy
        except ModuleNotFoundError as error:
            if error.name != "numpy":
                raise
            parser.error("Model evaluation requires NumPy. Install requirements-rl.txt")
        if any(seed in TRAIN_SEEDS for seed in args.seeds):
            parser.error("Choose evaluation seeds outside the reserved training range (10000–999999)")
        try:
            policy = MaskedPolicy.load(args.model)
            if policy.scenario != "intersection":
                raise ValueError("Use the Highway benchmark for Highway checkpoints")
        except (OSError, ValueError, KeyError) as error:
            parser.error(f"Cannot read PPO checkpoint: {error}")
    results = [
        compare_baselines(traffic, seed, args.seconds, policy=policy)
        for traffic in args.traffic for seed in args.seeds
    ]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
