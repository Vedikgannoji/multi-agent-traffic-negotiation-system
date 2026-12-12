import pytest

np = pytest.importorskip("numpy")

from simulation.rl_benchmark import compare_baselines
from simulation.rl_intersection import ACTIONS
from simulation.rl_ppo import MaskedPolicy, _advantages, train


def test_masked_distribution_and_ppo_gradient():
    rng = np.random.default_rng(7)
    policy = MaskedPolicy.initialize(48, rng)
    observations = rng.random((3, 48))
    masks = np.zeros((3, len(ACTIONS)), dtype=bool)
    masks[:, :3] = True
    _, probabilities, _ = policy._forward(observations, masks)
    assert np.all(probabilities[:, 3:] == 0)
    assert probabilities.sum(axis=1) == pytest.approx([1, 1, 1])
    actions = np.array([0, 1, 2])
    # Include a clipped positive sample, a clipped negative sample and an active sample.
    old_logs = np.log(probabilities[np.arange(3), actions] / [1.3, 0.7, 1.0])
    batch = (observations, masks, actions, old_logs, np.array([1., -1., 0.5]), np.array([1., -1., 1.]))
    _, gradients = policy._loss_and_gradients(*batch)
    for name in gradients:
        weights = policy.parameters[name]
        index = np.unravel_index(np.abs(gradients[name]).argmax(), weights.shape)
        original = weights[index]
        weights[index] = original + 1e-5
        upper, _ = policy._loss_and_gradients(*batch)
        weights[index] = original - 1e-5
        lower, _ = policy._loss_and_gradients(*batch)
        weights[index] = original
        assert gradients[name][index] == pytest.approx((upper - lower) / 2e-5, abs=1e-7)


def test_truncation_bootstraps_without_leaking_next_episode():
    rewards = np.array([1., 100.])
    values = np.array([2., 50.])
    next_values = np.array([3., 0.])
    advantages = _advantages(rewards, values, next_values, np.array([True, True]))
    assert advantages == pytest.approx([1 + 0.99 * 3 - 2, 50])


def test_trains_reproducibly_and_benchmarks_saved_checkpoint(tmp_path):
    policy, summary = train(steps=80, seed=7, duration=20, rollout_size=32)
    replay, _ = train(steps=80, seed=7, duration=20, rollout_size=32)
    assert summary["episodes"] == 2
    assert all(np.array_equal(weights, replay.parameters[name]) for name, weights in policy.parameters.items())

    checkpoint = tmp_path / "ppo.npz"
    policy.save(checkpoint, summary)
    loaded = MaskedPolicy.load(checkpoint)
    assert all(np.array_equal(weights, loaded.parameters[name]) for name, weights in policy.parameters.items())
    assert loaded.action(np.zeros(48), [False, True, *([False] * (len(ACTIONS) - 2))]) == 1
    metrics = compare_baselines("balanced", 42, 30, policy=loaded)["controllers"]
    assert set(metrics) == {"assisted", "pure_v2v", "ppo"}
    assert len({result["arrivals"] for result in metrics.values()}) == 1
    assert metrics["ppo"]["seconds"] == 30
    assert metrics["ppo"]["collisions"] == 0
    assert metrics["ppo"]["admission_decisions"]["opportunities"] > 0


def test_strategies_only_narrow_safe_actions_and_persist(tmp_path):
    pair = ACTIONS.index(("north", "south"))
    cross = ACTIONS.index(("north", "east"))
    mask = np.zeros(len(ACTIONS), dtype=bool)
    mask[[0, 1, pair]] = True
    only_wait = np.arange(len(ACTIONS)) == 0
    for strategy, expected in (("flexible", [0, 1, pair]), ("serve", [1, pair]), ("pair", [pair])):
        policy = MaskedPolicy.initialize(48, np.random.default_rng(7), strategy=strategy)
        assert np.flatnonzero(policy._policy_mask(mask)).tolist() == expected
        assert not policy._policy_mask(mask)[cross]
        assert policy.action(np.zeros(48), only_wait) == 0
        checkpoint = tmp_path / f"{strategy}.npz"
        policy.save(checkpoint, {})
        assert MaskedPolicy.load(checkpoint).strategy == strategy
