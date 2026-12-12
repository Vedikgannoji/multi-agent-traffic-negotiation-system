"""Headless Smart Intersection environment and deterministic traffic demand."""

import math
import random
from collections import deque
from dataclasses import dataclass
from itertools import combinations
from operator import index
from statistics import fmean

from simulation.direction import Direction, TurnType
from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager
from simulation.vehicle import VehicleAgent, VehicleState


PHYSICS_HZ = 20
DECISION_TICKS = PHYSICS_HZ // 2
DT = 1 / PHYSICS_HZ
DIRECTIONS = tuple(Direction.all())
ACTIONS = ((), *[(direction,) for direction in DIRECTIONS], *combinations(DIRECTIONS, 2))
TRAFFIC = {
    "balanced": (20, 20, 20, 20),
    "directional": (10, 12, 32, 36),
    "dense": (4, 4, 4, 4),
    "emergency": (16, 16, 16, 16),
}
BASELINES = ("assisted", "pure_v2v")


@dataclass(frozen=True)
class Arrival:
    tick: int
    source: str
    destination: str
    speed: float
    vehicle_type: str = "standard"


def generate_demand(traffic: str, seed: int, duration_ticks: int) -> tuple[Arrival, ...]:
    """Generate attempted ingress independently of the controller and spawn availability."""
    arrivals = []
    for source, mean_interval in zip(DIRECTIONS, TRAFFIC[traffic]):
        rng = random.Random(f"{seed}:{source}")
        tick = rng.randrange(0, 3 * PHYSICS_HZ)
        opposite = Direction.opposite(source)
        turns = [d for d in DIRECTIONS if d not in (source, opposite)]
        while tick < duration_ticks:
            destination = opposite if rng.random() < 0.75 else rng.choice(turns)
            arrivals.append(Arrival(tick, source, destination, round(rng.uniform(10, 18), 3)))
            tick += max(1, round(PHYSICS_HZ * rng.expovariate(1 / mean_interval)))

    if traffic == "emergency":
        rng = random.Random(f"{seed}:emergency")
        for index, kind in enumerate(("ambulance", "fire_truck", "police"), start=1):
            source = rng.choice(DIRECTIONS)
            arrivals.append(Arrival(duration_ticks * index // 5, source, Direction.opposite(source), 18, kind))
    return tuple(sorted(arrivals, key=lambda arrival: arrival.tick))


@dataclass
class Trip:
    arrival: Arrival
    vehicle: VehicleAgent | None = None
    wait_seconds: float = 0.0
    cleared: bool = False


def _p95(values):
    if not values:
        return None
    return round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 2)


def intersection_observation(manager, waits_by_id, pending_waits):
    """Build the same normalized features for seeded and live traffic."""
    intersection = manager.intersection
    lanes = {direction: [] for direction in DIRECTIONS}
    protected = set()
    for vehicle in manager.vehicles:
        direction = vehicle.route.source
        distance = intersection.get_distance_to_stop_line(vehicle)
        if distance >= 0 and vehicle.state != VehicleState.COLLIDED:
            lanes[direction].append((distance, vehicle))
        elif distance < 0 and not intersection.is_clear_for_admission(vehicle):
            protected.add(direction)

    priority = manager.priority_vehicle
    reservations = manager.negotiation_engine.confirmed_reservations

    observation = []
    for direction, incoming in lanes.items():
        pending = pending_waits.get(direction, ())
        distance, leader = min(incoming, default=(250.0, None), key=lambda item: item[0])
        waits = list(pending)
        waits.extend(waits_by_id.get(v.vehicle_id, 0.0) for _, v in incoming)
        observation.extend((
            min((len(incoming) + len(pending)) / 20, 1.0),
            min((sum(v.current_speed < 0.5 for _, v in incoming) + len(pending)) / 20, 1.0),
            min(max(waits, default=0.0) / 60, 1.0),
            min(distance / 250, 1.0),
            leader.current_speed / leader.max_speed if leader else 0.0,
            leader.desired_speed / leader.max_speed if leader else 0.0,
            float(direction in protected),
            float(any(v.vehicle_id in reservations for _, v in incoming)),
            float(priority is not None and priority.route.source == direction),
            *(float(leader is not None and leader.route.turn_type == turn) for turn in TurnType.all()),
        ))
    return tuple(observation)


def intersection_action_mask(manager, options):
    return tuple(
        all(lane in options for lane in lanes) and (
            len(lanes) < 2 or not manager.intersection.paths_conflict(
                options[lanes[0]].route, options[lanes[1]].route,
            )
        ) for lanes in ACTIONS
    )


class LiveIntersectionPolicy:
    """Run inference on the same physics and decision cadence used in training."""

    def __init__(self, policy):
        self.policy = policy
        self.remainder = 0.0
        self.tick = 0
        self._ids = ()
        self._waits = {}

    def advance(self, manager, elapsed):
        self.remainder += elapsed
        steps = int((self.remainder + 1e-9) / DT)
        self.remainder -= steps * DT
        for _ in range(steps):
            if self.tick % DECISION_TICKS == 0:
                options = manager.admission_options()
                mask = intersection_action_mask(manager, options)
                observation = intersection_observation(manager, self._waits, {})
                action = self.policy.action(observation, mask)
                self._ids = tuple(options[lane].vehicle_id for lane in ACTIONS[action])
            manager.update(DT, admit_ids=self._ids)
            self.tick += 1
            self._waits = {
                v.vehicle_id: self._waits.get(v.vehicle_id, 0.0) + DT * (v.current_speed < 0.5)
                for v in manager.vehicles if v.state != VehicleState.COLLIDED
                and manager.intersection.get_distance_to_stop_line(v) >= 0
            }


class IntersectionEnv:
    """Choose any safe single/pair of leaders, or wait, every half second."""

    def __init__(self, *, traffic="balanced", duration=120, controller="external"):
        if traffic not in TRAFFIC:
            raise ValueError(f"Unknown traffic profile: {traffic}")
        if type(duration) is not int or duration <= 0:
            raise ValueError("Duration must be a positive number of whole seconds")
        if controller not in ("external", *BASELINES):
            raise ValueError(f"Unknown controller: {controller}")
        self.traffic = traffic
        self.duration_ticks = duration * PHYSICS_HZ
        self.controller = controller

    def reset(self, *, seed=0):
        self.manager = FourWayTrafficManager(FourWayIntersection(), report_collisions=False)
        self.manager.set_control_mode("pure_v2v" if self.controller == "external" else self.controller)
        self.demand = generate_demand(self.traffic, seed, self.duration_ticks)
        self.tick = 0
        self._next_arrival = 0
        self._pending = {direction: deque() for direction in DIRECTIONS}
        self._trips = []
        self._active = {}
        self._done = False
        self._offer_arrivals()
        return self._observe()

    def _offer_arrivals(self):
        while self._next_arrival < len(self.demand) and self.demand[self._next_arrival].tick == self.tick:
            arrival = self.demand[self._next_arrival]
            trip = Trip(arrival)
            self._pending[arrival.source].append(trip)
            self._trips.append(trip)
            self._next_arrival += 1

    def _spawn_pending(self):
        for queue in self._pending.values():
            if not queue:
                continue
            trip = queue[0]
            arrival = trip.arrival
            vehicle = self.manager.spawn_vehicle(
                arrival.source, arrival.destination, arrival.speed, arrival.vehicle_type,
            )
            if vehicle is not None:
                trip.vehicle = vehicle
                self._active[vehicle.vehicle_id] = trip
                queue.popleft()

    def action_masks(self) -> tuple[bool, ...]:
        if self.controller != "external":
            raise ValueError("Action masks are available for external control")
        options = {} if self._done else self.manager.admission_options()
        return intersection_action_mask(self.manager, options)

    def _observe(self):
        info = {"time_seconds": self.tick * DT}
        if self.controller == "external":
            info["action_mask"] = self.action_masks()
        observation = intersection_observation(
            self.manager,
            {vid: trip.wait_seconds for vid, trip in self._active.items()},
            {direction: [trip.wait_seconds for trip in queue] for direction, queue in self._pending.items()},
        )
        return observation, info

    def step(self, action: int):
        if self.controller != "external":
            raise ValueError("Use run_baseline for built-in controllers")
        if self._done:
            raise RuntimeError("Reset the environment before starting another episode")
        try:
            action = index(action)
        except TypeError as error:
            raise ValueError("Action must be a valid action index") from error
        if not 0 <= action < len(ACTIONS):
            raise ValueError("Action must be a valid action index")
        options = self.manager.admission_options()
        lanes = ACTIONS[action]
        if not intersection_action_mask(self.manager, options)[action]:
            raise ValueError(f"Action {action} is masked")
        ids = tuple(options[lane].vehicle_id for lane in lanes)
        reward = self._advance(ids)
        terminated = self.manager.total_collisions > 0
        truncated = self.tick >= self.duration_ticks
        self._done = terminated or truncated
        observation, info = self._observe()
        return observation, reward, terminated, truncated, info

    def _advance(self, admit_ids):
        reward = 0.0
        for _ in range(min(DECISION_TICKS, self.duration_ticks - self.tick)):
            self._spawn_pending()
            previous_crossings = self.manager.intersection.total_safe_crossings
            previous_collisions = self.manager.total_collisions
            self.manager.update(DT, admit_ids=admit_ids)
            collisions = self.manager.total_collisions - previous_collisions
            crossings = self.manager.intersection.total_safe_crossings - previous_crossings
            wait_cost = self._record_wait()
            reward += crossings - 0.1 * wait_cost - 100 * collisions
            self.tick += 1
            self._offer_arrivals()
            if admit_ids is not None and collisions:
                break
        return reward

    def _record_wait(self):
        waiting = [trip for queue in self._pending.values() for trip in queue]
        intersection = self.manager.intersection
        for vid, trip in list(self._active.items()):
            vehicle = trip.vehicle
            if vehicle.state == VehicleState.COLLIDED or vehicle.has_exited_intersection:
                trip.cleared = vehicle.has_exited_intersection and vehicle.state != VehicleState.COLLIDED
                del self._active[vid]
            elif vehicle.current_speed < 0.5 and intersection.get_distance_to_stop_line(vehicle) >= 0:
                waiting.append(trip)

        cost = 0.0
        for trip in waiting:
            trip.wait_seconds += DT
            cost += DT * (1 + (trip.wait_seconds > 30) + 2 * (trip.arrival.vehicle_type != "standard"))
        return cost

    def run_baseline(self):
        if self.controller not in BASELINES:
            raise ValueError("Select a built-in controller to run a baseline")
        while self.tick < self.duration_ticks:
            self._advance(None)
        self._done = True
        return self.metrics()

    def metrics(self):
        waits = [trip.wait_seconds for trip in self._trips]
        cleared = sum(trip.cleared for trip in self._trips)
        emergency = [trip for trip in self._trips if trip.arrival.vehicle_type != "standard"]
        responses = [
            trip.vehicle.entered_at - trip.arrival.tick * DT for trip in emergency
            if trip.vehicle is not None and trip.vehicle.entered_at is not None
        ]
        return {
            "seconds": round(self.tick * DT, 2),
            "arrivals": len(self._trips),
            "cleared": cleared,
            "upstream_pending": sum(map(len, self._pending.values())),
            "not_cleared": len(self._trips) - cleared,
            "throughput_per_minute": round(60 * cleared / (self.tick * DT), 2) if self.tick else 0.0,
            "collisions": self.manager.total_collisions,
            "failed_crossings": self.manager.failed_crossings,
            "mean_wait_seconds": round(fmean(waits), 2) if waits else None,
            "p95_wait_seconds": _p95(waits),
            "p95_wait_by_direction": {
                direction: _p95([trip.wait_seconds for trip in self._trips if trip.arrival.source == direction])
                for direction in DIRECTIONS
            },
            "emergency_dispatched": len(emergency),
            "emergency_reached": len(responses),
            "emergency_mean_response_seconds": round(fmean(responses), 2) if responses else None,
            "emergency_p95_response_seconds": _p95(responses),
        }
