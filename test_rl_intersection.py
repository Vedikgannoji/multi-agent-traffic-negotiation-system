import pytest

from simulation.rl_benchmark import compare_baselines
from simulation.rl_intersection import ACTIONS, Arrival, IntersectionEnv


def at_gate(env, source, destination, kind="standard"):
    vehicle = env.manager.spawn_vehicle(source, destination, 15, kind)
    vehicle.position = env.manager.intersection.get_stop_position(source)
    return vehicle


@pytest.fixture
def empty_env(monkeypatch):
    monkeypatch.setattr("simulation.rl_intersection.generate_demand", lambda *_: ())
    env = IntersectionEnv(duration=30)
    env.reset()
    return env


def test_masks_conflicts_and_admits_compatible_pair(empty_env):
    env = empty_env
    north = at_gate(env, "north", "west")
    south = at_gate(env, "south", "north")
    east = at_gate(env, "east", "west")
    parallel = ACTIONS.index(("north", "south"))
    crossing = ACTIONS.index(("north", "east"))
    assert env.action_masks()[parallel]
    assert not env.action_masks()[crossing]
    with pytest.raises(ValueError, match="masked"):
        env.step(crossing)
    assert env.tick == 0

    _, _, terminated, _, info = env.step(parallel)
    distance = env.manager.intersection.get_distance_to_stop_line
    assert distance(north) < 0 and distance(south) < 0
    assert distance(east) >= 0
    assert not terminated
    assert not info["action_mask"][ACTIONS.index(("east",))]


def test_direct_admission_request_cannot_override_occupancy(empty_env):
    env = empty_env
    north = at_gate(env, "north", "south")
    east = at_gate(env, "east", "west")
    north.position = env.manager.intersection.y_min - 10
    assert env.manager.intersection.is_fully_clear(north, clearance=0)
    assert not env.manager.intersection.is_clear_for_admission(north)
    env.manager.update(0.05, admit_ids=(east.vehicle_id,))
    assert east.vehicle_id not in env.manager.negotiation_engine.confirmed_reservations
    assert east.position == env.manager.intersection.get_stop_position("east")

    north.position = env.manager.intersection.y_min - 20
    env.manager.update(0.05, admit_ids=(east.vehicle_id,))
    assert env.manager.intersection.get_distance_to_stop_line(east) < 0


def test_concurrent_requests_are_rechecked_at_grant_time(empty_env):
    env = empty_env
    north = at_gate(env, "north", "south")
    east = at_gate(env, "east", "west")
    env.manager.update(0.05, admit_ids=(north.vehicle_id, east.vehicle_id))
    reservations = env.manager.negotiation_engine.confirmed_reservations
    assert len(reservations) == 1
    assert env.manager.total_collisions == 0


def test_wait_action_serves_emergency_queue_after_committed_traffic(empty_env):
    env = empty_env
    leader = at_gate(env, "north", "south")
    emergency = env.manager.spawn_vehicle("north", "south", 18, "ambulance")
    emergency.position = leader.position + 40
    east = at_gate(env, "east", "west")
    east.position = 250
    assert not env.action_masks()[ACTIONS.index(("north",))]
    env.step(0)
    assert env.manager.intersection.get_distance_to_stop_line(leader) == 0

    for _ in range(34):
        env.step(0)
    assert emergency.entered_at is not None
    assert env.manager.total_collisions == 0


def test_demand_replay_counts_wait_for_blocked_and_unfinished_arrivals(monkeypatch):
    demand = (Arrival(0, "north", "south", 15), Arrival(0, "north", "west", 14))
    monkeypatch.setattr("simulation.rl_intersection.generate_demand", lambda *_: demand)
    for controller in ("assisted", "pure_v2v"):
        env = IntersectionEnv(duration=1, controller=controller)
        env.reset(seed=42)
        result = env.run_baseline()
        assert result["arrivals"] == 2
        assert result["upstream_pending"] == 1
        assert result["not_cleared"] == 2
        assert result["p95_wait_seconds"] == 1


def test_baseline_comparison_is_reproducible():
    comparison = compare_baselines("emergency", seed=42, duration=20)
    assert comparison == compare_baselines("emergency", seed=42, duration=20)
    assert comparison["demand_sha256"] != compare_baselines("emergency", seed=43, duration=20)["demand_sha256"]
    assisted, pure_v2v = comparison["controllers"].values()
    assert assisted["arrivals"] == pure_v2v["arrivals"]
    assert assisted["emergency_dispatched"] == pure_v2v["emergency_dispatched"] == 3


def test_external_rollout_is_deterministic():
    env = IntersectionEnv(duration=45)

    def replay():
        observation, info = env.reset(seed=42)
        assert len(observation) == 48
        assert info["time_seconds"] == 0
        trace = []
        for _ in range(90):
            action = max(i for i, valid in enumerate(info["action_mask"]) if valid)
            result = env.step(action)
            trace.append(result)
            info = result[-1]
        assert trace[-1][2:4] == (False, True)
        assert env.metrics()["cleared"] > 0
        return trace, env.metrics()

    first = replay()
    with pytest.raises(RuntimeError, match="Reset"):
        env.step(0)
    assert first == replay()


def test_external_collision_is_counted_and_terminates_without_writing_diagnostics(empty_env, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for source, destination in (("north", "south"), ("east", "west")):
        vehicle = at_gate(empty_env, source, destination)
        vehicle.position = 250

    _, reward, terminated, truncated, _ = empty_env.step(0)
    assert terminated and not truncated
    assert reward == -100
    assert empty_env.metrics()["collisions"] == 1
    assert not (tmp_path / "collision_diagnostics.txt").exists()
