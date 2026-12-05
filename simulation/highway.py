"""Highway agents, cooperative maneuvers and deterministic traffic arrivals."""

from collections import deque
from dataclasses import dataclass
import math
import random

from simulation.communication import MessageBus, MessageType, VehicleMessage
from simulation.direction import Route
from simulation.vehicle import VehicleAgent


ROAD_END = 700.0
RAMP_START = 145.0
MERGE_START = 230.0
RAMP_END = 420.0
STEP = 0.05
LANE_CHANGE_TIME = 1.2
VEHICLE_LENGTH = 5.0
BUMPER_GAP = 2.0
REQUEST_TTL = 5.0
GRANT_TTL = 0.65
LANES = ("right", "left", "ramp")
ARRIVAL_INTERVALS = {"light": (3.4, 5.2, 7.0), "steady": (2.3, 3.6, 5.2), "dense": (1.55, 2.65, 3.6)}


@dataclass
class Maneuver:
    vehicle: "HighwayVehicle"
    target: str
    kind: str
    created_at: float
    granted_at: float | None = None
    gap: tuple[int | None, int | None] = (None, None)

    @property
    def eta(self):
        if self.kind != "merge":
            return 0.0
        v = self.vehicle
        return max(0.0, MERGE_START - v.position) / max(1, v.speed)


class HighwayVehicle(VehicleAgent):
    """Vehicle agent with lane occupancy and an optional in-progress lane change."""

    LENGTH = VEHICLE_LENGTH

    def __init__(self, vehicle_id, lane, position, speed, spawned_at):
        super().__init__(vehicle_id, Route("west", "east"), position, speed, 32.0, spawned_at=spawned_at)
        self.lane = lane
        self.speed = speed
        self.target_lane = None
        self.change_elapsed = 0.0
        self.eligible_since = None
        self.retry_at = 0.0
        self.merge_since = None
        self.passing = None
        self.decision = "Cruising"
        self.hard_braking = False

    @property
    def occupied_lanes(self):
        return (self.lane, self.target_lane) if self.target_lane else (self.lane,)


class HighwaySimulation:
    """Run a one-way highway with a finite ramp and a common safety policy."""

    def __init__(self, seed=42, density="steady", v2v_enabled=True):
        self.seed = seed
        self.density = density
        self.v2v_enabled = v2v_enabled
        self.paused = False
        self.speed = 1.0
        self.sim_time = 0.0
        self._remainder = 0.0
        self.vehicles = []
        self.bus = MessageBus()
        self.requests = {}
        self.events = deque(maxlen=32)
        self._rng = {lane: random.Random(seed * 31 + index) for index, lane in enumerate(LANES)}
        self._arrivals = dict(zip(LANES, (0.0, 1.0, 3.0)))
        self._queues = {lane: deque() for lane in LANES}
        self._collision_pairs = set()
        self._next_id = 1
        self.metrics = dict(
            ramp_arrivals=0, merges=0, merge_delay_sum=0.0, exited=0,
            hard_brakes=0, collisions=0, lane_changes=0, overtakes=0,
            messages=0, expired_requests=0, revoked_grants=0,
        )

    def advance(self, elapsed):
        self._remainder += elapsed
        steps = int((self._remainder + 1e-9) / STEP)
        self._remainder -= steps * STEP
        for _ in range(steps):
            self.step()

    def step(self, *, arrivals=True):
        self.sim_time += STEP
        if arrivals:
            self._feed_traffic()
        lanes = self._lane_order()
        speed_targets = self._negotiate(lanes)
        self._drive(lanes, speed_targets)
        self._detect_collisions()
        self._finish_changes()
        self._remove_departures()

    def spawn(self, lane, speed):
        position = RAMP_START if lane == "ramp" else 0.0
        if any(lane in v.occupied_lanes and v.position - position < VEHICLE_LENGTH + 12
               for v in self.vehicles):
            return None
        vehicle = HighwayVehicle(self._next_id, lane, position, speed, self.sim_time)
        self._next_id += 1
        self.vehicles.append(vehicle)
        if lane == "ramp":
            self.metrics["ramp_arrivals"] += 1
        return vehicle

    def _feed_traffic(self):
        for lane, interval in zip(LANES, ARRIVAL_INTERVALS[self.density]):
            rng = self._rng[lane]
            while self._arrivals[lane] <= self.sim_time:
                self._queues[lane].append(rng.uniform(*{
                    "right": (16, 28), "left": (23, 30), "ramp": (17, 24),
                }[lane]))
                self._arrivals[lane] += interval * rng.uniform(0.78, 1.22)
            queue = self._queues[lane]
            if queue and self.spawn(lane, queue[0]) is not None:
                queue.popleft()

    def _lane_order(self):
        lanes = {lane: [] for lane in LANES}
        for v in sorted(self.vehicles, key=lambda vehicle: (-vehicle.position, vehicle.vehicle_id)):
            for lane in v.occupied_lanes:
                lanes[lane].append(v)
        return lanes

    @staticmethod
    def _neighbors(vehicle, lane):
        front, rear = None, None
        for other in lane:
            if other is vehicle:
                continue
            if other.position >= vehicle.position:
                front = other
            else:
                rear = other
                break
        return front, rear

    @staticmethod
    def _gap_is_safe(vehicle, front, rear):
        # Use closing speed over the whole lateral move and a minimum bumper gap.
        for follower, leader in ((vehicle, front), (rear, vehicle)):
            if follower is None or leader is None:
                continue
            gap = leader.position - follower.position - VEHICLE_LENGTH
            closing = max(0.0, follower.speed - leader.speed)
            if gap < BUMPER_GAP + 0.45 * follower.speed + closing * LANE_CHANGE_TIME:
                return False
        return True

    def _intent(self, v, lanes):
        if v.target_lane or v.position >= ROAD_END - 35:
            return None, None
        if v.lane == "ramp":
            if v.position >= MERGE_START - 45:
                return "right", "merge"
            return None, None
        if v.lane == "left" and v.passing is not None:
            passer = next((other for other in lanes["right"] if other.vehicle_id == v.passing), None)
            if passer is None or v.position - passer.position >= VEHICLE_LENGTH + BUMPER_GAP:
                return "right", "return"
        if v.lane == "right":
            front, _ = self._neighbors(v, lanes["right"])
            if front and v.position >= 70 and front.position - v.position < 42 and v.desired_speed > front.speed + 3:
                return "left", "pass"
        return None, None

    def _message(self, sender, message_type, request, **values):
        if not self.v2v_enabled:
            return
        self.bus.broadcast(VehicleMessage(sender.agent_id, self.sim_time, message_type, {
            "vehicle_id": request.vehicle.vehicle_id, "target": request.target,
            "maneuver": request.kind, **values,
        }))
        self.metrics["messages"] += 1

    def _event(self, request, action, **values):
        self.events.append({
            "time": round(self.sim_time, 2), "vehicle_id": request.vehicle.vehicle_id,
            "maneuver": request.kind, "lane": request.target, "action": action, **values,
        })

    def _request_maneuvers(self, lanes):
        for vehicle in self.vehicles:
            vid = vehicle.vehicle_id
            if vehicle.target_lane:
                continue
            request = self.requests.get(vid)
            if request is not None:
                if self.sim_time - request.created_at < REQUEST_TTL:
                    continue
                self.metrics["expired_requests"] += 1
                self._event(request, "Request expired")
                del self.requests[vid]
                vehicle.retry_at = self.sim_time + 0.35
                vehicle.decision = "Waiting to retry"

            target, kind = self._intent(vehicle, lanes)
            if target is None:
                vehicle.eligible_since = None
                vehicle.decision = "Passing" if vehicle.passing is not None else "Cruising"
                continue
            if vehicle.eligible_since is None:
                vehicle.eligible_since = self.sim_time
            if kind == "merge" and vehicle.merge_since is None:
                vehicle.merge_since = self.sim_time
            if self.sim_time < vehicle.retry_at:
                continue

            request = Maneuver(vehicle, target, kind, self.sim_time)
            self.requests[vid] = request
            self._message(vehicle, MessageType.INTENT, request, eta=round(request.eta, 2))
            self._event(request, "Requested gap" if self.v2v_enabled else "Checking gap", eta=round(request.eta, 2))

    def _gap_offers(self, lanes, pending):
        # Mainline vehicles can create a gap for a ramp merge. Passing and
        # returning use the same reservation checks on naturally available gaps.
        offers = {}
        for request in pending:
            if request.kind != "merge":
                continue
            v = request.vehicle
            _, rear = self._neighbors(v, lanes[request.target])
            if rear is None or rear.target_lane or rear.position < v.position - 85:
                continue
            if rear.vehicle_id in self.requests or request.target in offers:
                continue
            if not any(msg.payload["vehicle_id"] == v.vehicle_id
                       for msg in self.bus.receive(rear.agent_id)
                       if msg.message_type == MessageType.INTENT):
                continue
            gap = v.position - rear.position - VEHICLE_LENGTH
            # A stopped ramp vehicle can accelerate once it joins. Hold enough
            # room for that move without asking the mainline car to stop.
            target_speed = max(6.0, v.speed + (gap - 14.0) * 0.32)
            if target_speed >= rear.desired_speed:
                continue
            offers[request.target] = (rear, target_speed, request)
            rear.decision = f"Creating gap for V{v.vehicle_id}"
            self._message(rear, MessageType.YIELD, request, speed=round(target_speed, 2))
        return {rear.vehicle_id: speed for rear, speed, _ in offers.values()}

    def _negotiate(self, lanes):
        self._request_maneuvers(lanes)
        pending = sorted((r for r in self.requests.values() if not r.vehicle.target_lane), key=lambda r: (
            r.granted_at is None, r.kind != "merge", r.vehicle.eligible_since, r.vehicle.vehicle_id,
        ))
        if self.v2v_enabled:
            # Re-advertise active intents to cars entering radio range after the
            # initial broadcast. The bus only carries messages for this step.
            for r in pending:
                if r.created_at != self.sim_time:
                    self._message(r.vehicle, MessageType.INTENT, r, eta=round(r.eta, 2))
        speed_targets = self._gap_offers(lanes, pending) if self.v2v_enabled else {}

        claimed = set()
        for r in pending:
            v = r.vehicle
            front, rear = self._neighbors(v, lanes[r.target])
            gap = (front.vehicle_id if front else None, rear.vehicle_id if rear else None)
            key = (r.target, gap)
            in_window = v.position >= MERGE_START if r.kind == "merge" else v.position < ROAD_END - 35
            safe = in_window and key not in claimed and self._gap_is_safe(v, front, rear)
            if r.granted_at is not None:
                if not safe or r.gap != gap or self.sim_time - r.granted_at >= GRANT_TTL:
                    r.granted_at = None
                    r.gap = (None, None)
                    self.metrics["revoked_grants"] += 1
                    self._event(r, "Gap closed; waiting")
                    v.decision = "Checking next gap"
                    continue
                self._start_change(r, lanes)
                claimed.add(key)
            elif safe:
                if self.v2v_enabled:
                    r.granted_at = self.sim_time
                    r.gap = gap
                    self._message(rear or front or v, MessageType.GRANT, r, front=gap[0], rear=gap[1])
                    self._event(r, "Gap granted", front=gap[0], rear=gap[1])
                    v.decision = "Gap granted"
                else:
                    self._start_change(r, lanes)
                claimed.add(key)
            else:
                v.decision = "Waiting for gap"
        self.bus.clear_processed()
        return speed_targets

    def _start_change(self, r, lanes):
        v = r.vehicle
        if r.kind == "pass":
            front, _ = self._neighbors(v, lanes[v.lane])
            v.passing = front.vehicle_id if front else None
        v.target_lane = r.target
        v.change_elapsed = 0.0
        v.decision = {"merge": "Merging", "pass": "Moving left to pass", "return": "Returning right"}[r.kind]
        lanes[r.target].append(v)
        lanes[r.target].sort(key=lambda car: (-car.position, car.vehicle_id))
        self._message(v, MessageType.PROCEED, r)
        self._event(r, v.decision)

    def _drive(self, lanes, speed_targets):
        leaders = {v.vehicle_id: [] for v in self.vehicles}
        for lane in lanes.values():
            for front, rear in zip(lane, lane[1:]):
                leaders[rear.vehicle_id].append(front)

        for v in sorted(self.vehicles, key=lambda car: (-car.position, car.vehicle_id)):
            before = v.position
            speed_before = v.speed
            target = min(v.desired_speed, speed_targets.get(v.vehicle_id, v.desired_speed))
            limit = math.inf
            for front in leaders[v.vehicle_id]:
                space = front.position - before - VEHICLE_LENGTH - BUMPER_GAP
                target = min(target, max(0, front.speed + (space - 0.75 * v.speed) * 0.8))
                limit = min(limit, front.position - VEHICLE_LENGTH - BUMPER_GAP)
            if v.lane == "ramp" and not v.target_lane:
                limit = min(limit, RAMP_END)
                target = min(target, math.sqrt(2 * v.MAX_DECELERATION * max(0.0, RAMP_END - before)))
            v.speed += max(-v.MAX_DECELERATION * STEP, min(v.MAX_ACCELERATION * STEP, target - v.speed))
            v.position = max(before, min(before + v.speed * STEP, limit))
            v.speed = (v.position - before) / STEP
            deceleration = (speed_before - v.speed) / STEP
            braking = deceleration >= (3.0 if v.hard_braking else 4.5)
            if braking and not v.hard_braking:
                self.metrics["hard_brakes"] += 1
            v.hard_braking = braking

    def _detect_collisions(self):
        pairs = {
            frozenset((front.vehicle_id, rear.vehicle_id))
            for lane in self._lane_order().values()
            for front, rear in zip(lane, lane[1:])
            if front.position - rear.position < VEHICLE_LENGTH - 1e-6
        }
        self.metrics["collisions"] += len(pairs - self._collision_pairs)
        self._collision_pairs = pairs

    def _finish_changes(self):
        for v in self.vehicles:
            if v.target_lane is None:
                continue
            v.change_elapsed += STEP
            if v.change_elapsed + 1e-9 < LANE_CHANGE_TIME:
                continue
            v.lane = v.target_lane
            v.target_lane = None
            v.eligible_since = None
            r = self.requests.pop(v.vehicle_id)
            self.metrics["lane_changes"] += 1
            if r.kind == "merge":
                self.metrics["merges"] += 1
                self.metrics["merge_delay_sum"] += self.sim_time - v.merge_since
                v.decision = "Merge complete"
            elif r.kind == "return":
                self.metrics["overtakes"] += 1
                v.passing = None
                v.decision = "Overtake complete"
            else:
                v.decision = "Passing"
            self._event(r, v.decision)

    def _remove_departures(self):
        remaining = []
        for v in self.vehicles:
            if v.position < ROAD_END or v.target_lane:
                remaining.append(v)
                continue
            self.metrics["exited"] += 1
            self.requests.pop(v.vehicle_id, None)
        self.vehicles = remaining

    def get_metrics(self):
        m = self.metrics
        return {
            **{name: val for name, val in m.items() if name != "merge_delay_sum"},
            "merge_success_pct": round(100 * m["merges"] / m["ramp_arrivals"], 1) if m["ramp_arrivals"] else None,
            "avg_merge_delay": round(m["merge_delay_sum"] / m["merges"], 2) if m["merges"] else None,
            "throughput_per_min": round(60 * m["exited"] / self.sim_time, 2) if self.sim_time else 0.0,
        }

    def get_state(self):
        return {
            "scenario": "highway",
            "sim_time": round(self.sim_time, 2),
            "geometry": {"length": ROAD_END, "ramp_start": RAMP_START, "merge_start": MERGE_START,
                         "ramp_end": RAMP_END, "vehicle_length": VEHICLE_LENGTH},
            "control": {"paused": self.paused, "speed": self.speed, "seed": self.seed,
                        "density": self.density, "v2v_enabled": self.v2v_enabled},
            "metrics": self.get_metrics(),
            "events": list(self.events),
            "requests": [
                {"id": v.vehicle_id, "kind": r.kind, "target": r.target,
                 "eta": round(r.eta, 1),
                 "state": "changing" if v.target_lane else "granted" if r.granted_at is not None else "requested",
                 "front": r.gap[0], "rear": r.gap[1]}
                for r in self.requests.values() for v in (r.vehicle,)
            ],
            "vehicles": [
                {"id": v.vehicle_id, "lane": v.lane, "target": v.target_lane,
                 "progress": round(v.change_elapsed / LANE_CHANGE_TIME, 3) if v.target_lane else 0,
                 "position": round(v.position, 2), "speed": round(v.speed, 1),
                 "decision": v.decision, "origin": "ramp" if v.merge_since is not None or v.lane == "ramp" else "mainline"}
                for v in self.vehicles
            ],
        }


def compare_highway_modes(seed, density, duration=120):
    """Replay the same arrival schedule for both policies at a fixed horizon."""
    results = {}
    for enabled in (True, False):
        simulation = HighwaySimulation(seed, density, enabled)
        simulation.advance(duration)
        results["v2v" if enabled else "baseline"] = simulation.get_metrics()
    return {"seed": seed, "density": density, "duration": duration, **results}
