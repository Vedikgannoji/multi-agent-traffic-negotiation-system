"""Seeded highway rollouts for masked learning of ordinary cooperative gap offers."""

import argparse
import json
from operator import index

from simulation.highway import ARRIVAL_INTERVALS, MERGE_POLICY_TICKS, STEP, HighwaySimulation


HIGHWAY_PROFILES = (*ARRIVAL_INTERVALS, "emergency")
HIGHWAY_ACTIONS = (("default",), ("early_hold",), ("longer_roll",))


class HighwayEnv:
    def __init__(self, *, traffic="steady", duration=120, v2v_enabled=True, stop_on_collision=True):
        self.traffic = traffic
        self.duration_ticks = round(duration / STEP)
        self.v2v_enabled = v2v_enabled
        self.stop_on_collision = stop_on_collision

    def reset(self, *, seed=0):
        self.simulation = HighwaySimulation(seed, "steady" if self.traffic == "emergency" else self.traffic,
                                            self.v2v_enabled)
        self._tick = 0
        self._ended = False
        self._emergencies = [(self.duration_ticks // 4, "ramp", "ambulance"),
                             (self.duration_ticks // 2, "right", "police")] if self.traffic == "emergency" else []
        self._ramp_wait = 0.0
        self._opportunities = 0
        self._adaptive_decisions = 0
        return self._observe()

    def _observe(self):
        observation, mask = self.simulation._offer_context
        return observation, {"action_mask": mask, "time_seconds": self._tick * STEP}

    def step(self, action):
        if self._ended:
            raise RuntimeError("Reset the environment before starting another episode")
        sim = self.simulation
        action = index(action)
        mask = sim._offer_context[1]
        if not 0 <= action < len(HIGHWAY_ACTIONS) or not mask[action]:
            raise ValueError(f"Action {action} is masked")
        sim.merge_action = action
        self._opportunities += any(mask[1:])
        self._adaptive_decisions += action != 0
        reward = 0.0
        terminated = False
        for _ in range(min(MERGE_POLICY_TICKS, self.duration_ticks - self._tick)):
            if self._emergencies and self._emergencies[0][0] <= self._tick:
                _, lane, kind = self._emergencies[0]
                if sim.spawn(lane, 29.0, kind) is not None:
                    self._emergencies.pop(0)
            previous = sim.metrics.copy()
            sim.step()
            self._tick += 1
            wait = STEP * (len(sim._queues["ramp"]) + sum(v.lane == "ramp" and v.speed < 2 for v in sim.vehicles))
            self._ramp_wait += wait
            collision = sim.metrics["collisions"] > previous["collisions"]
            reward += (sim.metrics["merges"] - previous["merges"]
                       + 1.2 * (sim.metrics["exited"] - previous["exited"])
                       - 0.07 * wait - 6.0 * (sim.metrics["hard_brakes"] - previous["hard_brakes"])
                       - 100 * int(collision))
            if collision and self.stop_on_collision:
                terminated = True
                break
        truncated = self._tick >= self.duration_ticks
        self._ended = terminated or truncated
        observation, info = self._observe()
        return observation, reward, terminated, truncated, info

    def metrics(self):
        return {
            **self.simulation.get_metrics(), "ramp_wait_seconds": round(self._ramp_wait, 2),
            "policy_opportunities": self._opportunities, "adaptive_decisions": self._adaptive_decisions,
            "emergency_pending": len(self._emergencies), "seconds": round(self._tick * STEP, 2),
        }


def compare_highway_policy(traffic, seed, duration, policy):
    controllers = {}
    for name in ("baseline", "v2v", "ppo") if policy is not None else ("baseline", "v2v"):
        env = HighwayEnv(traffic=traffic, duration=duration, v2v_enabled=name != "baseline", stop_on_collision=False)
        observation, info = env.reset(seed=seed)
        while True:
            action = policy.action(observation, info["action_mask"]) if name == "ppo" else 0
            observation, _, terminated, truncated, info = env.step(action)
            if terminated or truncated:
                break
        controllers[name] = env.metrics()
    return {"traffic": traffic, "seed": seed, "duration": duration, "controllers": controllers}


def main():
    from simulation.rl_ppo import MaskedPolicy, TRAIN_SEEDS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--traffic", nargs="+", choices=HIGHWAY_PROFILES, default=list(HIGHWAY_PROFILES))
    parser.add_argument("--seeds", type=int, nargs="+", default=[91, 317, 1109])
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if args.seconds <= 0 or any(seed in TRAIN_SEEDS for seed in args.seeds):
        parser.error("Use positive duration and seeds outside the training range")
    model = MaskedPolicy.load(args.model)
    if model.scenario != "highway":
        parser.error("The checkpoint must be trained for Highway")
    print(json.dumps([compare_highway_policy(t, s, args.seconds, model) for t in args.traffic for s in args.seeds], indent=2))


if __name__ == "__main__":
    main()
