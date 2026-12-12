"""Regression coverage for smart intersection admission and emergency priority."""

import random

import pytest

from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager
from simulation.vehicle import AgentState, VehicleState


def test_v2v_links_include_delivered_status_between_compatible_lanes():
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    north = manager.spawn_vehicle("north", "south", 15)
    south = manager.spawn_vehicle("south", "north", 15)
    far = manager.spawn_vehicle("east", "west", 15)
    north.position = 250
    south.position = 250
    manager.update(0.2)

    links = manager.get_v2v_links()
    assert {(link["sender_id"], link["receiver_id"], link["type"]) for link in links} == {
        (north.vehicle_id, south.vehicle_id, "STATUS"),
        (south.vehicle_id, north.vehicle_id, "STATUS"),
    }
    assert len(links) == 2
    assert all(link["sender_state"] == "crossing" for link in links)
    assert not far.message_inbox
    assert not manager.negotiation_engine.yield_locks

    north.position = 500
    south.position = 0
    manager.update(0.9)
    assert manager.get_v2v_links() == []


def test_v2v_status_links_report_the_received_state_and_decision():
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    sender = manager.spawn_vehicle("north", "south", 15)
    receiver = manager.spawn_vehicle("south", "north", 15)
    sender.position = 320
    receiver.position = 180
    sender.agent_state = AgentState.YIELDING
    sender.negotiation_outcome = "YIELD"
    sender.broadcast_status(manager.message_bus, 0, force=True)
    receiver.receive_messages(manager.message_bus)

    sender.agent_state = AgentState.NEGOTIATING
    sender.negotiation_outcome = "PROCEED"
    sender.reservation_state = "CONFIRMED"
    assert manager.get_v2v_links() == [{
        "sender_id": sender.vehicle_id, "receiver_id": receiver.vehicle_id,
        "type": "STATUS", "timestamp": 0, "sender_state": "yielding",
        "negotiation_outcome": "YIELD", "reservation_state": "NONE",
    }]


def test_reservation_arbiter_grants_crossings_without_v2v_and_clears_links_on_mode_change():
    manager = FourWayTrafficManager(FourWayIntersection())
    north = manager.spawn_vehicle("north", "south", 15)
    east = manager.spawn_vehicle("east", "west", 15)
    for vehicle in (north, east):
        vehicle.position = manager.intersection.get_stop_position(vehicle.route.source)

    manager.update(0.4)
    assert manager.intersection.total_reservations > 0
    assert not manager.negotiation_engine.yield_locks
    assert manager.get_v2v_stats()["total_messages_sent"] == 0
    assert manager.get_v2v_stats()["total_messages_received"] == 0
    assert manager.get_v2v_links() == []

    manager.set_control_mode("pure_v2v")
    manager.update(0.2)
    assert manager.get_v2v_links()
    manager.set_control_mode("assisted")
    before = manager.get_v2v_stats()
    manager.update(0.2)
    after = manager.get_v2v_stats()
    for counter in ("total_messages_sent", "total_messages_received"):
        assert after[counter] == before[counter] > 0
    assert after["messages_per_second"] == 0
    assert after["average_neighbors_per_vehicle"] == 0
    assert not manager.get_v2v_links()
    manager.set_control_mode("pure_v2v")
    assert not manager.get_v2v_links()
    assert manager.total_collisions == 0


def test_v2v_links_show_each_delivered_negotiation_message_type():
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    north = manager.spawn_vehicle("north", "south", 15)
    east = manager.spawn_vehicle("east", "west", 15)
    # First status exchange happens as both vehicles start outside negotiation range.
    north.position = 352
    east.position = 148
    manager.update(0.2)
    north.position = 330
    east.position = 170
    manager.update(0.15)

    links = manager.get_v2v_links()
    assert {link["type"] for link in links} == {"STATUS", "INTENT", "PRIORITY", "PROCEED", "YIELD"}
    for receiver in (north, east):
        for link in (link for link in links if link["receiver_id"] == receiver.vehicle_id):
            assert any(message.message_type.value == link["type"] and message.timestamp == link["timestamp"]
                       for message in receiver.message_inbox)


@pytest.mark.parametrize("mode", ["assisted", "pure_v2v"])
@pytest.mark.parametrize("source, opposite", [
    ("north", "south"), ("south", "north"), ("east", "west"), ("west", "east"),
])
@pytest.mark.parametrize("vehicle_type", ["standard", "ambulance"])
def test_opposing_straight_path_can_enter_while_first_vehicle_is_crossing(mode, source, opposite, vehicle_type):
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(mode)
    leader = manager.spawn_vehicle(source, opposite, 15, vehicle_type=vehicle_type)
    follower = manager.spawn_vehicle(opposite, source, 15)
    leader.position = 250
    leader.speed = 15
    follower.position = manager.intersection.get_stop_position(opposite)
    follower.speed = 0

    for _ in range(10):
        manager.update(0.05)
        assert not follower.v2v_yield_locked
        assert follower.negotiation_outcome != "YIELD"
        assert manager.total_collisions == 0

    assert manager.intersection.is_in_intersection(leader)
    assert manager.intersection.get_distance_to_stop_line(follower) < 0


@pytest.mark.parametrize("mode", ["assisted", "pure_v2v"])
@pytest.mark.parametrize("source, intent, opposite", [("north", "west", "south"), ("east", "north", "west")])
@pytest.mark.parametrize("vehicle_type", ["standard", "ambulance"])
def test_opposing_lanes_run_in_parallel_with_turn_intent(mode, source, intent, opposite, vehicle_type):
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(mode)
    turning = manager.spawn_vehicle(source, intent, 15, vehicle_type=vehicle_type)
    through = manager.spawn_vehicle(opposite, source, 15)
    assert turning.route.conflicts_with(through.route)
    turning.position = 250
    through.position = manager.intersection.get_stop_position(opposite)

    for _ in range(10):
        manager.update(0.05)
        assert not through.v2v_yield_locked
        assert not manager.negotiation_engine.conflict_edges

    assert manager.intersection.is_in_intersection(turning)
    assert manager.intersection.get_distance_to_stop_line(through) < 0
    assert manager.total_collisions == 0


@pytest.mark.parametrize("seed", [42, 2026])
def test_pure_v2v_replays_collision_at_demo_density(seed, monkeypatch):
    rng = random.Random(seed)
    monkeypatch.setattr(random, "choice", rng.choice)
    monkeypatch.setattr(random, "uniform", rng.uniform)
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    for _ in range(12_000):
        if len(manager.vehicles) < 8:
            manager.spawn_vehicle()
        manager.update(2 / 60)
        assert manager.total_collisions == 0
        if manager.intersection.total_safe_crossings >= 40 and manager._sim_time >= 205:
            break
    assert manager.intersection.total_safe_crossings >= 40
    assert manager._sim_time >= 205


@pytest.mark.parametrize("mode", ["assisted", "pure_v2v"])
@pytest.mark.parametrize("vehicle_type", ["ambulance", "fire_truck", "police"])
def test_emergency_priority_drains_committed_traffic(mode, vehicle_type):
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(mode)
    committed = manager.spawn_vehicle("west", "east", 15)
    committed.position = 250
    committed.speed = 15
    ordinary = manager.spawn_vehicle("east", "west", 15)
    ordinary.position = 174
    emergency = manager.spawn_vehicle("north", "south", 15, vehicle_type=vehicle_type)
    emergency.position = 338

    manager.update(0.05)
    assert manager.get_emergency_stats()["priority_vehicle_id"] == emergency.vehicle_id
    assert manager.get_emergency_stats()["last_response_seconds"] is None
    assert next(v for v in manager.get_state() if v["id"] == emergency.vehicle_id)["vehicle_type"] == vehicle_type
    for _ in range(600):
        manager.update(0.05)
        if emergency.entered_at is not None:
            break
    assert committed.has_exited_intersection
    assert emergency.entered_at is not None
    assert manager.intersection.get_distance_to_stop_line(ordinary) >= 0
    stats = manager.get_emergency_stats()
    assert stats["dispatched"] == stats["reached_intersection"] == 1
    assert stats["last_response_seconds"] == round(emergency.entered_at - emergency.spawned_at, 2)
    assert manager.total_collisions == 0

    for _ in range(500):
        manager.update(0.05)
        if ordinary.has_exited_intersection:
            break
    assert ordinary.has_exited_intersection
    assert manager.get_emergency_stats()["priority_vehicle_id"] is None
    manager.reset()
    assert manager.get_emergency_stats()["dispatched"] == 0
    assert manager.get_emergency_stats()["last_response_seconds"] is None


def test_collision_pair_counts_two_failed_vehicles_once():
    manager = FourWayTrafficManager(FourWayIntersection())
    a = manager.spawn_vehicle("east", "west", 15)
    b = manager.spawn_vehicle("north", "south", 15)
    a.position = 228  # Centre outside, but its bumper overlaps the crossing vehicle.
    b.position = 238
    manager._detect_collisions()
    manager._detect_collisions()
    assert a.state == b.state == VehicleState.COLLIDED
    stats = manager.get_safety_stats()
    assert stats["total_collisions"] == 1
    assert stats["total_failed_crossings"] == 2
    assert stats["total_crossing_attempts"] == 2

@pytest.mark.parametrize("initial, switched", [("assisted", "pure_v2v"), ("pure_v2v", "assisted")])
def test_switch_modes_with_vehicle_already_committed(initial, switched):
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(initial)
    committed = manager.spawn_vehicle("north", "south", 15)
    committed.position = 310  # Past the stop line, before entering the box.
    committed.speed = 15
    waiting = manager.spawn_vehicle("east", "west", 15)
    waiting.position = 180
    manager.update(0.05)
    manager.set_control_mode(switched)
    for _ in range(1200):
        manager.update(0.05)
        assert manager.total_collisions == 0
        if waiting.has_exited_intersection:
            break
    assert committed.has_exited_intersection and waiting.has_exited_intersection

@pytest.mark.parametrize("mode", ["assisted", "pure_v2v"])
def test_emergency_behind_queue_requests_priority_from_lane_head(mode):
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode(mode)
    lead = manager.spawn_vehicle("north", "south", 15)
    lead.position = 335
    second = manager.spawn_vehicle("north", "south", 15)
    second.position = 377
    emergency = manager.spawn_vehicle("north", "south", 15, vehicle_type="police")
    emergency.position = 419
    competing = manager.spawn_vehicle("east", "west", 15)
    competing.position = 181

    manager.update(0.05)
    assert manager.get_emergency_stats()["priority_vehicle_id"] == emergency.vehicle_id
    for _ in range(1200):
        manager.update(0.05)
        assert manager.total_collisions == 0
        if emergency.entered_at is not None:
            break
    assert manager.intersection.is_fully_clear(lead)
    assert second.is_past_intersection(manager.intersection.center_x, manager.intersection.center_y)
    assert emergency.entered_at is not None
    assert competing.has_exited_intersection


def test_pure_v2v_releases_emergency_as_soon_as_conflicting_rear_clears():
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    blocker = manager.spawn_vehicle("east", "west", 10)
    blocker.position = 282
    blocker.speed = 10
    emergency = manager.spawn_vehicle("north", "south", 15, vehicle_type="ambulance")
    emergency.position = 320

    manager.update(0.05)
    assert emergency.v2v_yield_locked
    assert emergency.speed == 0

    for _ in range(20):
        manager.update(0.05)
        if not emergency.v2v_yield_locked:
            break

    assert manager.intersection.is_clear_for_admission(blocker)
    assert not manager.intersection.is_fully_clear(blocker)
    assert not emergency.v2v_yield_locked
    assert emergency.yielding_visual_timer == 0
    assert emergency.speed > 0
    assert manager.total_collisions == 0
