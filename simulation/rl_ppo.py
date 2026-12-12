"""Masked PPO for the traffic simulator, using a small NumPy actor-critic."""

import argparse
import json
from pathlib import Path

import numpy as np

from simulation.rl_intersection import ACTIONS, TRAFFIC, IntersectionEnv


TRAIN_SEEDS = range(10_000, 1_000_000)
ADMISSION_STRATEGIES = ("flexible", "serve", "pair")
_ACTION_SIZES = np.array([len(lanes) for lanes in ACTIONS])
_CHECKPOINT_VERSION = 1
_GAMMA = 0.99
_GAE_LAMBDA = 0.95
_CLIP = 0.2
_ENTROPY_WEIGHT = 0.01
_VALUE_WEIGHT = 0.5
_LEARNING_RATE = 0.0003
_OBSERVATION_SIZES = {"intersection": 48, "highway": 9}


class MaskedPolicy:
    def __init__(self, parameters, strategy="flexible", *, scenario="intersection"):
        if strategy not in ADMISSION_STRATEGIES or (scenario != "intersection" and strategy != "flexible"):
            raise ValueError(f"Unknown admission strategy: {strategy}")
        self.parameters = parameters
        self.strategy = strategy
        self.scenario = scenario
        self.actions = scenario_actions(scenario)

    @classmethod
    def initialize(cls, observation_size, rng, *, strategy="flexible", scenario="intersection"):
        hidden = 64
        count = len(scenario_actions(scenario))
        return cls({
            "input_weights": rng.normal(0, np.sqrt(2 / observation_size), (observation_size, hidden)),
            "input_bias": np.zeros(hidden),
            "policy_weights": rng.normal(0, 0.01, (hidden, count)),
            "policy_bias": np.zeros(count),
            "value_weights": rng.normal(0, 1 / np.sqrt(hidden), hidden),
            "value_bias": np.zeros(1),
        }, strategy, scenario=scenario)

    def _policy_mask(self, masks):
        if self.strategy == "flexible":
            return masks
        # Narrow the simulator mask. Preserve wait as the fallback when no lane can be served.
        sizes = np.minimum(_ACTION_SIZES, 1) if self.strategy == "serve" else _ACTION_SIZES
        best = np.where(masks, sizes, -1).max(axis=-1, keepdims=True)
        return masks & (sizes == best)

    def _forward(self, observations, masks):
        params = self.parameters
        hidden = np.tanh(observations @ params["input_weights"] + params["input_bias"])
        logits = hidden @ params["policy_weights"] + params["policy_bias"]
        logits = np.where(self._policy_mask(masks), logits, -np.inf)
        weights = np.exp(logits - logits.max(axis=-1, keepdims=True))
        probabilities = weights / weights.sum(axis=-1, keepdims=True)
        values = hidden @ params["value_weights"] + params["value_bias"][0]
        return hidden, probabilities, values

    def action(self, observation, mask):
        """Choose the highest-probability valid action for evaluation."""
        _, probabilities, _ = self._forward(np.asarray(observation), np.asarray(mask))
        return int(probabilities.argmax())

    def save(self, path, training):
        metadata = json.dumps({
            "version": _CHECKPOINT_VERSION, "actions": self.actions, "scenario": self.scenario,
            "strategy": self.strategy, "training": training,
        })
        with path.open("wb") as checkpoint:
            np.savez_compressed(checkpoint, metadata=metadata, **self.parameters)

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as checkpoint:
            metadata = json.loads(checkpoint["metadata"].item())
            scenario = metadata.get("scenario", "intersection")
            if metadata["version"] != _CHECKPOINT_VERSION or metadata["actions"] != [list(action) for action in scenario_actions(scenario)]:
                raise ValueError("Checkpoint is incompatible with this scenario's action space")
            parameters = {name: checkpoint[name] for name in checkpoint.files if name != "metadata"}
            policy = cls(parameters, metadata.get("strategy", "flexible"), scenario=scenario)
            hidden = parameters["input_bias"].size
            actions = len(policy.actions)
            shapes = {
                "input_weights": (_OBSERVATION_SIZES[scenario], hidden), "input_bias": (hidden,),
                "policy_weights": (hidden, actions), "policy_bias": (actions,),
                "value_weights": (hidden,), "value_bias": (1,),
            }
            if not hidden or any(parameters[name].shape != shape or parameters[name].dtype.kind != "f"
                                 or not np.isfinite(parameters[name]).all() for name, shape in shapes.items()):
                raise ValueError("Invalid parameter shapes or values in PPO checkpoint")
            return policy

    def _loss_and_gradients(self, observations, masks, actions, old_logs, advantages, returns):
        hidden, probabilities, values = self._forward(observations, masks)
        params = self.parameters
        rows = np.arange(len(actions))
        log_probs = np.log(np.maximum(probabilities, 1e-30))
        ratios = np.exp(log_probs[rows, actions] - old_logs)
        clipped_objective = np.minimum(ratios * advantages, np.clip(ratios, 1 - _CLIP, 1 + _CLIP) * advantages)
        active = np.where(advantages >= 0, ratios <= 1 + _CLIP, ratios >= 1 - _CLIP)
        log_gradient = -ratios * advantages * active
        logits_gradient = -probabilities * log_gradient[:, None]
        logits_gradient[rows, actions] += log_gradient

        mean_log_prob = (probabilities * log_probs).sum(axis=1, keepdims=True)
        logits_gradient += _ENTROPY_WEIGHT * probabilities * (log_probs - mean_log_prob)
        logits_gradient /= len(actions)
        value_errors = values - returns
        value_gradient = _VALUE_WEIGHT * value_errors / len(actions)
        hidden_gradient = (
            logits_gradient @ params["policy_weights"].T + value_gradient[:, None] * params["value_weights"]
        ) * (1 - hidden ** 2)
        loss = -clipped_objective.mean() + _VALUE_WEIGHT * (value_errors ** 2).mean() / 2
        loss += _ENTROPY_WEIGHT * mean_log_prob.mean()
        return loss, {
            "input_weights": observations.T @ hidden_gradient,
            "input_bias": hidden_gradient.sum(axis=0),
            "policy_weights": hidden.T @ logits_gradient,
            "policy_bias": logits_gradient.sum(axis=0),
            "value_weights": hidden.T @ value_gradient,
            "value_bias": np.array([value_gradient.sum()]),
        }


class Adam:
    def __init__(self, parameters):
        self.parameters = parameters
        self.first = {name: np.zeros_like(value) for name, value in parameters.items()}
        self.second = {name: np.zeros_like(value) for name, value in parameters.items()}
        self.steps = 0

    def step(self, gradients):
        self.steps += 1
        norm = np.sqrt(sum(np.sum(gradient ** 2) for gradient in gradients.values()))
        scale = min(1.0, 0.5 / max(norm, 1e-8))
        for name, param in self.parameters.items():
            gradient = gradients[name] * scale
            self.first[name] = 0.9 * self.first[name] + 0.1 * gradient
            self.second[name] = 0.999 * self.second[name] + 0.001 * gradient ** 2
            mean = self.first[name] / (1 - 0.9 ** self.steps)
            variance = self.second[name] / (1 - 0.999 ** self.steps)
            param -= _LEARNING_RATE * mean / (np.sqrt(variance) + 1e-8)


def _advantages(rewards, values, bootstraps, episode_ends):
    advantages = np.empty_like(values)
    carry = 0.0
    for step in reversed(range(len(values))):
        residual = rewards[step] + _GAMMA * bootstraps[step] - values[step]
        carry = residual + _GAMMA * _GAE_LAMBDA * carry * (not episode_ends[step])
        advantages[step] = carry
    return advantages


def scenario_actions(scenario):
    if scenario == "intersection":
        return ACTIONS
    if scenario == "highway":
        from simulation.rl_highway import HIGHWAY_ACTIONS
        return HIGHWAY_ACTIONS
    raise ValueError(f"Unknown scenario: {scenario}")


def train(*, steps, seed, duration=120, rollout_size=512, progress=None,
          strategy="flexible", initial_policy=None, scenario="intersection"):
    if steps <= 0 or rollout_size <= 0:
        raise ValueError("Training steps and rollout size must be positive")
    rng = np.random.default_rng(seed)
    action_count = len(scenario_actions(scenario))
    if scenario == "highway":
        from simulation.rl_highway import HighwayEnv, HIGHWAY_PROFILES
        profiles = HIGHWAY_PROFILES
        env = HighwayEnv(duration=duration)
    else:
        profiles = tuple(TRAFFIC)
        env = IntersectionEnv(duration=duration)
    episodes = 0

    def reset_episode():
        # Rotate profiles so even short runs encounter each demand pattern.
        env.traffic = profiles[episodes % len(profiles)]
        return env.reset(seed=int(rng.integers(TRAIN_SEEDS.start, TRAIN_SEEDS.stop)))

    observation, info = reset_episode()
    if initial_policy is None:
        policy = MaskedPolicy.initialize(len(observation), rng, strategy=strategy, scenario=scenario)
    else:
        if initial_policy.scenario != scenario:
            raise ValueError("Initial checkpoint must match the training scenario")
        policy = MaskedPolicy({name: value.copy() for name, value in initial_policy.parameters.items()},
                              strategy, scenario=scenario)
    optimizer = Adam(policy.parameters)
    collisions = 0

    for start in range(0, steps, rollout_size):
        rollout = []
        for _ in range(min(rollout_size, steps - start)):
            mask = np.asarray(info["action_mask"])
            _, probabilities, value = policy._forward(np.asarray(observation), mask)
            action = int(rng.choice(action_count, p=probabilities))
            next_observation, reward, terminated, truncated, next_info = env.step(action)
            done = terminated or truncated
            next_value = 0.0 if terminated else policy._forward(
                np.asarray(next_observation), np.asarray(next_info["action_mask"]),
            )[2]
            rollout.append((observation, mask, action, np.log(probabilities[action]), reward, value, next_value, done))
            if done:
                episodes += 1
                collisions += env.metrics()["collisions"]
                observation, info = reset_episode()
            else:
                observation, info = next_observation, next_info

        obs, masks, actions, logs, rewards, values, bootstraps, ends = map(np.asarray, zip(*rollout))
        advantages = _advantages(rewards, values, bootstraps, ends)
        returns = advantages + values
        advantages = (advantages - advantages.mean()) / max(advantages.std(), 1e-8)
        batch = (obs, masks, actions, logs, advantages, returns)
        for _ in range(4):
            permutation = rng.permutation(len(rollout))
            for offset in range(0, len(rollout), 64):
                indices = permutation[offset:offset + 64]
                _, gradients = policy._loss_and_gradients(*(feature[indices] for feature in batch))
                optimizer.step(gradients)
        if progress is not None:
            progress(start + len(rollout), episodes, collisions)

    return policy, {"steps": steps, "seed": seed, "seconds": duration, "episodes": episodes, "collisions": collisions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=12_000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--scenario", choices=("intersection", "highway"), default="intersection")
    parser.add_argument("--strategy", choices=ADMISSION_STRATEGIES, default="flexible")
    parser.add_argument("--initial-model", type=Path, help="Warm-start policy and value weights from a checkpoint")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.steps <= 0 or args.seed < 0 or args.seconds <= 0:
        parser.error("--steps and --seconds must be positive and --seed must be non-negative")
    if args.scenario == "highway" and args.strategy != "flexible":
        parser.error("Highway training uses the flexible strategy")
    if args.output is None:
        args.output = Path(f"artifacts/rl/{args.scenario}_ppo.npz")

    def progress(completed, episodes, collisions):
        if completed == args.steps or completed % 2048 == 0:
            print(f"{completed}/{args.steps} steps, {episodes} episodes, {collisions} collisions", flush=True)

    try:
        initial_policy = MaskedPolicy.load(args.initial_model) if args.initial_model else None
    except (OSError, ValueError, KeyError) as error:
        parser.error(f"Cannot read initial PPO checkpoint: {error}")
    policy, summary = train(
        steps=args.steps, seed=args.seed, duration=args.seconds, progress=progress,
        strategy=args.strategy, initial_policy=initial_policy, scenario=args.scenario,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    policy.save(args.output, summary)
    print(f"Saved checkpoint to {args.output}")


if __name__ == "__main__":
    main()
