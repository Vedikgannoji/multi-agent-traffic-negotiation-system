import math

import pytest

from simulation.communication import MessageType
from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager
from simulation.highway import MERGE_HOLD_POSITION, RAMP_STOP, HighwaySimulation, HighwayVehicle, Maneuver
from simulation.rl_highway import HighwayEnv, compare_highway_policy
from simulation.rl_intersection import LiveIntersectionPolicy


@pytest.mark.parametrize("scenario, observation_size, action_count", [("intersection", 48, 11), ("highway", 9, 3)])
def test_bundled_models_load_and_respect_the_wait_only_mask(scenario, observation_size, action_count):
    pytest.importorskip("numpy")
    from simulation.rl_runtime import load_policy

    policy = load_policy(scenario)
    assert policy.scenario == scenario
    assert policy.action([0.0] * observation_size, [True] + [False] * (action_count - 1)) == 0


def test_live_intersection_uses_a_safe_mask_and_keeps_v2v_active():
    manager = FourWayTrafficManager(FourWayIntersection())
    manager.set_control_mode("pure_v2v")
    north = manager.spawn_vehicle("north", "south", 15)
    east = manager.spawn_vehicle("east", "west", 15)
    for vehicle in (north, east):
        vehicle.position = manager.intersection.get_stop_position(vehicle.route.source)

    class FirstAvailable:
        def action(self, observation, mask):
            assert len(observation) == 48
            return next((action for action, valid in enumerate(mask) if action and valid), 0)

    driver = LiveIntersectionPolicy(FirstAvailable())
    driver.advance(manager, 0.4)
    assert manager.intersection.get_distance_to_stop_line(north) < 0
    assert manager.intersection.get_distance_to_stop_line(east) >= 0
    assert not manager.total_collisions
    assert manager.get_v2v_links()


def test_highway_policy_can_adjust_regular_hold_but_never_emergency_timing():
    sim = HighwaySimulation()
    ramp = HighwayVehicle(1, "ramp", RAMP_STOP, 0, 0)
    ramp.merge_since = 0.0
    rear = HighwayVehicle(2, "right", MERGE_HOLD_POSITION - 4, 3, 0)
    rear.desired_speed = 20
    sim.vehicles.extend((ramp, rear))
    request = Maneuver(ramp, "right", "merge", 0)
    sim._message(ramp, MessageType.INTENT, request)

    sim.sim_time = 2.0
    sim.merge_action = 1
    assert sim._gap_offer(request, rear)[rear.vehicle_id][1] == MERGE_HOLD_POSITION
    assert sim._offer_context[1] == (True, True, False)

    sim.sim_time = 3.2
    sim.merge_action = 2
    assert math.isinf(sim._gap_offer(request, rear)[rear.vehicle_id][1])
    emergency = HighwayVehicle(3, "right", rear.position - 35, 23, 0, "police")
    sim.vehicles.append(emergency)
    assert sim._gap_offer(request, rear)[rear.vehicle_id][1] == MERGE_HOLD_POSITION


def test_highway_offline_and_live_policy_use_same_decision_cadence():
    class RollLonger:
        def action(self, observation, mask):
            return 2 if mask[2] else 0

    policy = RollLonger()
    metrics = compare_highway_policy("dense", 307, 45, policy)["controllers"]
    live = HighwaySimulation(307, "dense", policy=policy)
    live.advance(45)
    assert live.get_metrics()["exited"] == metrics["ppo"]["exited"]
    assert live.get_metrics()["merges"] == metrics["ppo"]["merges"]
    assert live.get_metrics()["collisions"] == metrics["ppo"]["collisions"] == 0
    assert live.get_state()["control"]["learned_merge"]
    env = HighwayEnv()
    env.reset(seed=42)
    with pytest.raises(ValueError, match="masked"):
        env.step(1)


def test_learned_modes_are_opt_in_and_reset_cleanly(monkeypatch):
    from fastapi import HTTPException
    from backend import main

    class DefaultAction:
        def action(self, observation, mask):
            return 0

    intersection = FourWayIntersection()
    manager = FourWayTrafficManager(intersection)
    monkeypatch.setattr(main, "intersection", intersection)
    monkeypatch.setattr(main, "manager", manager)
    monkeypatch.setattr(main, "highway", HighwaySimulation())
    monkeypatch.setattr(main, "intersection_ppo", None)
    monkeypatch.setattr(main, "load_policy", lambda _: DefaultAction())

    assert main.get_simulation_state()["control"]["control_mode"] == "assisted"
    main.update_control_mode(main.ControlModeRequest(mode="ppo"))
    assert main.get_simulation_state()["control"]["control_mode"] == "ppo"
    assert manager.control_mode == "pure_v2v"
    main.reset_simulation()
    assert main.get_simulation_state()["control"]["control_mode"] == "assisted"

    with pytest.raises(HTTPException) as invalid:
        main.start_highway_run(main.HighwayRunRequest(learned_merge=True, v2v_enabled=False))
    assert invalid.value.status_code == 400
    assert main.start_highway_run(main.HighwayRunRequest(learned_merge=True))["control"]["learned_merge"]
    assert not main.start_highway_run(main.HighwayRunRequest())["control"]["learned_merge"]
