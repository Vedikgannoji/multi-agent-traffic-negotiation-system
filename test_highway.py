"""Acceptance checks for highway maneuvers and the seeded comparison."""

import pytest

from simulation.highway import (
    HighwaySimulation, HighwayVehicle, LANE_CENTERS, MERGE_END, RAMP_STOP,
    WAIT_LINE, compare_highway_modes, ramp_pose,
)


def place(sim, lane, position, speed):
    vehicle = HighwayVehicle(sim._next_id, lane, position, speed, 0)
    sim._next_id += 1
    sim.vehicles.append(vehicle)
    return vehicle


def test_competing_requests_only_grant_one_claim_on_a_gap():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", RAMP_STOP, 0)
    passing = place(sim, "left", RAMP_STOP - 2, 20)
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
    merger = place(sim, "ramp", RAMP_STOP, 0)
    rear = place(sim, "right", RAMP_STOP - 70, 14)
    sim.step(arrivals=False)
    assert sim.requests[merger.vehicle_id].granted_at is not None

    rear.position = merger.position - 6.5
    rear.speed = 24
    sim.step(arrivals=False)
    assert sim.requests[merger.vehicle_id].granted_at is None
    assert merger.target_lane is None
    assert sim.get_metrics()["revoked_grants"] == 1
    assert sim.get_metrics()["collisions"] == 0


def test_expired_request_waits_behind_the_line_then_drives_the_ramp_curve():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", RAMP_STOP, 0)
    merger.desired_speed = 20
    front = place(sim, "right", RAMP_STOP + 3, 0)
    rear = place(sim, "right", RAMP_STOP - 15, 0)
    for _ in range(120):
        sim.step(arrivals=False)

    assert sim.get_metrics()["expired_requests"] >= 1
    assert merger.position + merger.LENGTH / 2 == WAIT_LINE
    assert merger.target_lane is None
    assert sim.requests[merger.vehicle_id].created_at >= 5
    assert merger.pose() == (LANE_CENTERS["ramp"], 0.0)
    sim.vehicles.remove(front)
    sim.vehicles.remove(rear)
    observed_curve = False
    for _ in range(300):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
        if WAIT_LINE < merger.position < MERGE_END:
            observed_curve = True
            assert merger.pose() == ramp_pose(merger.position)
            assert merger.occupied_lanes == ("ramp", "right")
    assert observed_curve
    assert merger.position > MERGE_END and merger.lane == "right"
    assert merger.pose() == (LANE_CENTERS["right"], 0.0)
    assert sim.get_metrics()["merges"] == 1


def test_overtake_waits_for_occupied_return_lane_then_completes():
    sim = HighwaySimulation()
    slow = place(sim, "right", 125, 12)
    fast = place(sim, "right", 100, 24)
    saw_steering = False
    for _ in range(150):
        sim.step(arrivals=False)
        if fast.target_lane:
            lateral, tangent = fast.pose()
            saw_steering |= LANE_CENTERS["left"] < lateral < LANE_CENTERS["right"] and tangent < 0
        if fast.lane == "left":
            break
    assert saw_steering
    assert fast.lane == "left"
    assert fast.passing == slow.vehicle_id
    assert sim.get_metrics()["overtakes"] == 0

    fast.position = slow.position + 25
    fast.lane_ready_at = sim.sim_time
    blocker = place(sim, "right", fast.position + 4, fast.speed)
    sim.step(arrivals=False)
    assert sim.requests[fast.vehicle_id].granted_at is None
    assert fast.target_lane is None

    blocker.position = fast.position + 85
    for _ in range(110):
        sim.step(arrivals=False)
    assert fast.lane == "right"
    assert sim.get_metrics()["overtakes"] == 1
    assert sim.get_metrics()["collisions"] == 0


def test_no_overtake_for_a_transient_slowdown_or_near_the_exit():
    sim = HighwaySimulation()
    lead = place(sim, "right", 133, 21)
    ego = place(sim, "right", 110, 24)
    lead.speed = 13
    for _ in range(40):
        sim.step(arrivals=False)
        assert ego.target_lane is None
    lead.position, ego.position = 665, 645
    lead.desired_speed = lead.speed = 10
    for _ in range(28):
        sim.step(arrivals=False)
        assert ego.target_lane is None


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


def test_gap_offer_meters_a_real_recipient_before_the_wait_line():
    speeds = {}
    for enabled in (True, False):
        sim = HighwaySimulation(v2v_enabled=enabled)
        ramp = place(sim, "ramp", RAMP_STOP - 5, 5)
        leader = place(sim, "right", ramp.position + 4, 12)
        follower = place(sim, "right", RAMP_STOP - 73, 20)
        sim.step(arrivals=False)
        speeds[enabled] = follower.speed
        assert follower.speed >= 20 - follower.MAX_DECELERATION * 0.05 - 1e-9
        links = sim.get_state()["links"]
        if enabled:
            assert {"from": follower.vehicle_id, "to": ramp.vehicle_id, "kind": "yield"} in links
            assert all(ramp.vehicle_id in (link["from"], link["to"]) for link in links)
            assert {link["to"] for link in links if link["kind"] == "intent"} == {
                leader.vehicle_id, follower.vehicle_id,
            }
        else:
            assert links == []
    assert speeds[True] < speeds[False]


def test_collision_detector_counts_an_overlap_once():
    sim = HighwaySimulation()
    rear = place(sim, "right", 100, 0)
    place(sim, "right", rear.position + 3, 0)
    sim.step(arrivals=False)
    sim.step(arrivals=False)
    assert sim.get_metrics()["collisions"] == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_emergency_corridor_waits_for_right_lane_clearance(enabled):
    sim = HighwaySimulation(v2v_enabled=enabled)
    ambulance = sim.spawn("left", 29, "ambulance")
    ambulance.position = 200
    before = place(sim, "left", 233, 18)
    blocked = place(sim, "right", 235, 18)
    sim.step(arrivals=False)
    assert before.target_lane is None
    assert sim.get_metrics()["emergency_active"] == 1

    if enabled:
        assert sim.requests[before.vehicle_id].kind == "yield"
        assert sim.requests[before.vehicle_id].granted_at is None
        assert {"from": ambulance.vehicle_id, "to": before.vehicle_id, "kind": "priority"} in sim.get_state()["links"]
    else:
        assert before.vehicle_id not in sim.requests
        assert sim.get_state()["links"] == []

    sim.vehicles.remove(blocked)
    for _ in range(200):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
    assert (before.lane == "right") == enabled
    assert sim.get_metrics()["emergency_yields"] == int(enabled)


def test_emergency_ramp_queue_preserves_order_and_existing_commitment():
    sim = HighwaySimulation()
    fire_truck = sim.spawn("ramp", 29, "fire_truck")
    fire_truck.position = RAMP_STOP - 35
    head = place(sim, "ramp", RAMP_STOP, 0)
    head.desired_speed = 21
    sim.step(arrivals=False)
    assert sim.requests[head.vehicle_id].priority_for == fire_truck.vehicle_id
    assert fire_truck.vehicle_id not in sim.requests
    sim.step(arrivals=False)
    assert head.occupied_lanes == ("ramp", "right")

    head_request = sim.requests[head.vehicle_id]
    for _ in range(500):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
        if fire_truck.lane != "ramp":
            break
        if head.target_lane:
            assert sim.requests[head.vehicle_id] is head_request
    assert head.lane != "ramp"
    assert fire_truck.lane == "right"
    assert sim.get_metrics()["merges"] == 2


def test_emergency_lane_change_preserves_a_committed_normal_lane_change():
    sim = HighwaySimulation()
    overtaker = place(sim, "right", 100, 24)
    place(sim, "right", 125, 12)
    for _ in range(100):
        sim.step(arrivals=False)
        if overtaker.target_lane == "left":
            break
    assert overtaker.target_lane == "left"
    request = sim.requests[overtaker.vehicle_id]

    police = sim.spawn("right", 30, "police")
    police.position = overtaker.position - 45
    for _ in range(220):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
        if not overtaker.target_lane:
            break
        assert sim.requests[overtaker.vehicle_id] is request
        assert overtaker.occupied_lanes == ("right", "left")
    assert overtaker.lane == "left"
    assert request.kind == "pass"


@pytest.mark.parametrize("seed", [17, 42])
@pytest.mark.parametrize("enabled", [True, False])
def test_seeded_emergency_vehicles_complete_in_dense_traffic(seed, enabled):
    sim = HighwaySimulation(seed, "dense", enabled)
    schedule = [(11, "left", "ambulance"), (30, "right", "police"), (49, "ramp", "fire_truck")]
    for _ in range(4800):
        if schedule and sim.sim_time >= schedule[0][0]:
            _, lane, vehicle_type = schedule[0]
            if sim.spawn(lane, 29, vehicle_type):
                schedule.pop(0)
        sim.step()
    if not enabled:
        # With cooperation disabled, a dense ramp queue has to wait for
        # naturally available gaps as the existing demand clears.
        for _ in range(4800):
            if sim.get_metrics()["emergency_active"] == 0:
                break
            sim.step(arrivals=False)
    metrics = sim.get_metrics()
    assert metrics["emergency_dispatched"] == metrics["emergency_completed"] == 3
    assert metrics["emergency_active"] == 0
    assert metrics["avg_emergency_response"] > 0
    assert (metrics["emergency_yields"] > 0) == enabled
    assert metrics["collisions"] == 0

def test_highway_spawn_matches_a_slow_queue_before_entry():
    sim = HighwaySimulation()
    stopped = place(sim, "right", 20, 0)
    fire_truck = sim.spawn("right", 29, "fire_truck")

    assert fire_truck.desired_speed == 29
    assert 0 < fire_truck.speed < 10
    assert stopped.position - fire_truck.position >= 20
    for _ in range(30):
        sim.step(arrivals=False)
    assert sim.get_metrics()["collisions"] == 0
