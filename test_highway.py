"""Acceptance checks for highway maneuvers and the seeded comparison."""

import pytest

from simulation.highway import (
    HighwaySimulation, HighwayVehicle, LANE_CENTERS, MERGE_END, RAMP_CREEP_SPEED,
    RAMP_STAGE_STOP, RAMP_STOP, STEP, WAIT_LINE, compare_highway_modes, ramp_pose,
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


def test_expired_request_creeps_on_the_ramp_then_merges_after_clearance():
    sim = HighwaySimulation()
    merger = place(sim, "ramp", RAMP_STOP, 0)
    merger.desired_speed = 20
    blockers = [place(sim, "right", x, 0) for x in range(int(RAMP_STOP) - 7, RAMP_STAGE_STOP + 12, 8)]
    for _ in range(175):
        sim.step(arrivals=False)

    assert sim.get_metrics()["expired_requests"] >= 1
    assert merger.position == RAMP_STAGE_STOP
    assert merger.target_lane is None
    assert sim.requests[merger.vehicle_id].created_at >= 5
    assert merger.pose() == ramp_pose(merger.position)
    assert merger.occupied_lanes == ("ramp",)
    for blocker in blockers:
        sim.vehicles.remove(blocker)
    observed_curve = False
    for _ in range(300):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
        if merger.target_lane and WAIT_LINE < merger.position < MERGE_END:
            observed_curve = True
            assert merger.pose() == ramp_pose(merger.position)
            assert merger.occupied_lanes == ("ramp", "right")
    assert observed_curve
    assert merger.position > MERGE_END and merger.lane == "right"
    assert merger.pose() == (LANE_CENTERS["right"], 0.0)
    assert sim.get_metrics()["merges"] == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_ramp_crosses_wait_line_at_a_crawl_and_only_one_vehicle_stages(enabled):
    sim = HighwaySimulation(v2v_enabled=enabled)
    ramp = place(sim, "ramp", RAMP_STOP - 55, 18)
    following = place(sim, "ramp", RAMP_STOP - 80, 18)
    for offset in range(-60, 50, 8):
        place(sim, "right", RAMP_STOP + offset, 0)

    crossing_speed = None
    for _ in range(260):
        before, speed = ramp.position, ramp.speed
        sim.step(arrivals=False)
        if before < WAIT_LINE <= ramp.position:
            crossing_speed = ramp.speed
        assert speed - ramp.speed <= ramp.MAX_DECELERATION * STEP + 1e-8
        assert ramp.occupied_lanes == ("ramp",)
        assert following.position <= RAMP_STOP
    assert 0 < crossing_speed <= RAMP_CREEP_SPEED + 0.1
    assert ramp.position == RAMP_STAGE_STOP
    assert ramp.target_lane is None
    assert sim.get_metrics()["collisions"] == 0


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
    blocker = place(sim, "right", fast.position + 4, fast.desired_speed)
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


@pytest.mark.parametrize(("left_speed", "extra_right_car"), [(18, False), (11, True)])
def test_pass_requires_both_lighter_traffic_and_a_speed_gain(left_speed, extra_right_car):
    sim = HighwaySimulation()
    ego = place(sim, "right", 100, 24)
    place(sim, "right", 125, 12)
    place(sim, "left", 129, left_speed)
    if extra_right_car:
        place(sim, "right", 148, 12)

    for _ in range(48):
        sim.step(arrivals=False)
        assert ego.vehicle_id not in sim.requests
        assert ego.lane == "right"


@pytest.mark.parametrize("enabled", [True, False])
def test_completed_pass_defers_return_to_a_slower_right_lane(enabled):
    sim = HighwaySimulation(v2v_enabled=enabled)
    ego = place(sim, "left", 230, 24)
    passed = place(sim, "right", 190, 12)
    slower_ahead = place(sim, "right", 261, 13)
    ego.passing = passed.vehicle_id

    sim.step(arrivals=False)
    assert ego.pass_cleared
    assert ego.vehicle_id not in sim.requests
    sim.vehicles.remove(slower_ahead)

    for _ in range(120):
        sim.step(arrivals=False)
    assert ego.lane == "right"
    assert sim.get_metrics()["overtakes"] == 1
    assert sim.get_metrics()["collisions"] == 0


@pytest.mark.parametrize("seed", [17, 42, 2026])
def test_dense_replay_progresses_in_both_modes_without_collisions(seed):
    results = compare_highway_modes(seed, "dense")
    for name in ("v2v", "baseline"):
        metrics = results[name]
        assert metrics["collisions"] == 0
        assert metrics["merges"] > 0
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


def test_mainline_follower_keeps_space_until_the_ramp_merge_finishes():
    gaps = {}
    for enabled in (True, False):
        sim = HighwaySimulation(v2v_enabled=enabled)
        ramp = place(sim, "ramp", RAMP_STAGE_STOP - 4, 10)
        follower = place(sim, "right", ramp.position - 16.5, 10)
        leader = place(sim, "right", ramp.position + 55, 10)
        yield_link = {"from": follower.vehicle_id, "to": ramp.vehicle_id, "kind": "yield"}
        for _ in range(30):
            sim.step(arrivals=False)

        assert ramp.occupied_lanes == ("ramp", "right")
        assert (yield_link in sim.get_state()["links"]) == enabled
        assert leader.speed == pytest.approx(10)
        gaps[enabled] = ramp.position - follower.position
        for _ in range(120):
            if not ramp.target_lane:
                break
            sim.step(arrivals=False)
        sim.step(arrivals=False)
        assert ramp.lane == "right"
        assert yield_link not in sim.get_state()["links"]
        assert sim.get_metrics()["merges"] == 1
        assert sim.get_metrics()["collisions"] == 0
    assert gaps[True] > gaps[False] + 1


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


@pytest.mark.parametrize("enabled", [True, False])
def test_emergency_clearance_slows_the_receiving_follower(enabled):
    sim = HighwaySimulation(v2v_enabled=enabled)
    ambulance = sim.spawn("left", 29, "ambulance")
    ambulance.position = 185
    yielding = place(sim, "left", 240, 22)
    follower = place(sim, "right", 225, 24)
    unrelated = place(sim, "right", 300, 24)

    sim.step(arrivals=False)
    assert yielding.target_lane is None
    assert (follower.speed < 23.9) == enabled
    assert unrelated.speed == pytest.approx(24)
    if enabled:
        assert {"from": follower.vehicle_id, "to": yielding.vehicle_id, "kind": "yield"} in (
            sim.get_state()["links"]
        )

    for _ in range(100):
        sim.step(arrivals=False)
        assert sim.get_metrics()["collisions"] == 0
    assert (yielding.lane == "right") == enabled


def test_ramp_gap_offer_does_not_slow_an_emergency_vehicle():
    sim = HighwaySimulation()
    place(sim, "ramp", RAMP_STOP - 5, 5)
    emergency = sim.spawn("right", 23, "ambulance")
    emergency.position = RAMP_STOP - 65

    sim.step(arrivals=False)

    assert emergency.speed == pytest.approx(23)
    assert not any(link["kind"] == "yield" and link["from"] == emergency.vehicle_id
                   for link in sim.get_state()["links"])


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
