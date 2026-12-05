"""Acceptance checks for highway maneuvers and the seeded comparison."""

import pytest

from simulation.highway import HighwaySimulation, HighwayVehicle, RAMP_END, compare_highway_modes


def place(sim, lane, position, speed):
    vehicle = HighwayVehicle(len(sim.vehicles) + 1, lane, position, speed, 0)
    sim.vehicles.append(vehicle)
    return vehicle


def test_competing_requests_only_grant_one_claim_on_a_gap():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", 300, 20)
    passing = place(sim, "left", 295, 20)
    passing.passing = 999  # The passed car has already left the scene.

    sim.step(arrivals=False)

    assert sim.requests[merger.vehicle_id].granted_at is not None
    assert sim.requests[passing.vehicle_id].granted_at is None
    assert merger.target_lane is None
    sim.step(arrivals=False)
    assert merger.target_lane == "right"
    assert passing.target_lane is None
    assert sim.get_metrics()["collisions"] == 0


def test_grant_is_revoked_when_a_rear_vehicle_closes_the_gap():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", 300, 20)
    rear = place(sim, "right", 255, 20)
    sim.step(arrivals=False)
    assert sim.requests[merger.vehicle_id].granted_at is not None

    rear.position = merger.position - 6.5
    rear.speed = 24
    sim.step(arrivals=False)
    assert sim.requests[merger.vehicle_id].granted_at is None
    assert merger.target_lane is None
    assert sim.get_metrics()["revoked_grants"] == 1
    assert sim.get_metrics()["collisions"] == 0


def test_expired_ramp_request_retries_without_crossing_a_closed_gap():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", RAMP_END, 0)
    front = place(sim, "right", RAMP_END + 3, 0)
    rear = place(sim, "right", RAMP_END - 15, 0)
    for _ in range(120):
        sim.step(arrivals=False)

    assert sim.get_metrics()["expired_requests"] >= 1
    assert merger.position == RAMP_END
    assert merger.target_lane is None
    assert sim.requests[merger.vehicle_id].created_at >= 5
    sim.vehicles.remove(front)
    sim.vehicles.remove(rear)
    for _ in range(35):
        sim.step(arrivals=False)
    assert merger.lane == "right"
    assert sim.get_metrics()["merges"] == 1


def test_overtake_waits_for_occupied_return_lane_then_completes():
    sim = HighwaySimulation()
    slow = place(sim, "right", 160, 12)
    fast = place(sim, "right", 130, 21)
    for _ in range(44):
        sim.step(arrivals=False)
    assert fast.lane == "left"
    assert fast.passing == slow.vehicle_id

    fast.position = slow.position + 15
    blocker = place(sim, "right", fast.position + 4, fast.speed)
    sim.step(arrivals=False)
    assert sim.requests[fast.vehicle_id].granted_at is None
    assert fast.target_lane is None

    # Let the adjacent car lead by enough room for a safe return.
    blocker.position = fast.position + 65
    for _ in range(35):
        sim.step(arrivals=False)
    assert fast.lane == "right"
    assert sim.get_metrics()["overtakes"] == 1
    assert sim.get_metrics()["collisions"] == 0


@pytest.mark.parametrize("seed", [17, 42, 2026])
def test_dense_replay_progresses_in_both_modes_without_collisions(seed):
    results = compare_highway_modes(seed, "dense")
    for name in ("v2v", "baseline"):
        metrics = results[name]
        assert metrics["collisions"] == 0
        assert metrics["merges"] > 0
        assert metrics["overtakes"] > 0
        assert metrics["throughput_per_min"] > 0
    assert results["v2v"]["messages"] > 0
    assert results["baseline"]["messages"] == 0


def test_wall_clock_batching_preserves_the_seeded_run():
    fast = HighwaySimulation(seed=7)
    realtime = HighwaySimulation(seed=7)
    fast.advance(12)
    for _ in range(720):
        realtime.advance(1 / 60)
    assert fast.get_state() == realtime.get_state()


def test_gap_offer_slows_a_mainline_follower_within_comfort_limit():
    speeds = {}
    for enabled in (True, False):
        sim = HighwaySimulation(v2v_enabled=enabled)
        place(sim, "ramp", 215, 14)
        follower = place(sim, "right", 193, 22)
        sim.step(arrivals=False)
        speeds[enabled] = follower.speed
        assert follower.speed >= 22 - follower.MAX_DECELERATION * 0.05 - 1e-9
    assert speeds[True] < speeds[False]


def test_collision_detector_counts_an_overlap_once():
    sim = HighwaySimulation()
    rear = place(sim, "right", 100, 0)
    place(sim, "right", rear.position + 3, 0)
    sim.step(arrivals=False)
    sim.step(arrivals=False)
    assert sim.get_metrics()["collisions"] == 1
