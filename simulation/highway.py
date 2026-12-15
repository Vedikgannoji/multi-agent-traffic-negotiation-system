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
RAMP_APPROACH_END = 235.0
WAIT_LINE = 345.0
MERGE_END = 415.0
STEP = 0.05
LANE_CHANGE_TIME = 2.6
VEHICLE_LENGTH = 5.0
RAMP_STOP = WAIT_LINE - VEHICLE_LENGTH / 2
RAMP_REQUEST_DISTANCE = 65.0
RAMP_CREEP_SPEED = 8.0
RAMP_APPROACH_DECELERATION = 1.6
MERGE_OFFER_DISTANCE = 40.0
RADIO_RANGE = 110.0
EMERGENCY_BEACON_INTERVAL = 0.5
MERGE_HOLD_POSITION = RAMP_STOP - 16.0
MERGE_HOLD_DELAY = 3.0
MERGE_POLICY_TICKS = 10
MERGE_HOLD_DELAYS = (MERGE_HOLD_DELAY, 2.0, 4.0)
NO_GAP_DECISION = ((0.0,) * 9, (True, False, False))
MERGE_REAR_HEADWAY = 0.75
MERGE_FOLLOW_HEADWAY = 1.05
MERGE_FOLLOW_BUFFER = 3.0
APPROACH_DECELERATION = 2.5
PASS_CONFIRM_TIME = 1.2
PASS_COOLDOWN = 4.0
PASS_LOOKAHEAD = 110.0
PASS_MIN_SPEED_GAIN = 3.5
LANE_CENTERS = {"left": 0.0, "right": 3.7, "ramp": 15.5}
BUMPER_GAP = 2.0
REQUEST_TTL = 5.0
GRANT_TTL = 0.65
LANES = ("right", "left", "ramp")
ARRIVAL_INTERVALS = {"light": (3.4, 5.2, 7.0), "steady": (2.3, 3.6, 5.2), "dense": (1.55, 2.65, 3.6)}


def curve_segment(position, start, end, start_y, end_y):
    """Return lateral position and tangent for a smooth steering transition."""
    progress = min(1.0, max(0.0, (position - start) / (end - start)))
    blend = progress ** 3 * (10 + progress * (-15 + 6 * progress))
    slope = (end_y - start_y) * 30 * progress ** 2 * (1 - progress) ** 2 / (end - start)
    return start_y + (end_y - start_y) * blend, slope


def ramp_pose(position):
    if position < WAIT_LINE:
        return curve_segment(position, RAMP_START, RAMP_APPROACH_END, 22.0, LANE_CENTERS["ramp"])
    return curve_segment(position, WAIT_LINE, MERGE_END, LANE_CENTERS["ramp"], LANE_CENTERS["right"])


# The road drawing and vehicles both sample the same ramp centerline.
RAMP_PATH = [(position, round(ramp_pose(position)[0], 4))
             for position in range(int(RAMP_START), int(MERGE_END) + 1, 2)]
# Leave two lane widths between the ramp vehicle's nose and the right-lane
# centerline while it still lacks clearance to enter mainline traffic.
RAMP_STAGE_STOP = max(position for position in range(int(WAIT_LINE), int(MERGE_END))
                      if ramp_pose(position + VEHICLE_LENGTH / 2)[0]
                      >= LANE_CENTERS["right"] + 2 * (LANE_CENTERS["right"] - LANE_CENTERS["left"]))


@dataclass
class Maneuver:
    vehicle: "HighwayVehicle"
    target: str
    kind: str
    created_at: float
    granted_at: float | None = None
    gap: tuple[int | None, int | None] = (None, None)
    peers: tuple[int, ...] = ()
    pass_target: int | None = None
    grant_peer: int | None = None
    priority_for: int | None = None

    @property
    def eta(self):
        if self.kind != "merge":
            return 0.0
        v = self.vehicle
        return max(0.0, RAMP_STOP - v.position) / max(1, v.speed)


class HighwayVehicle(VehicleAgent):
    """Vehicle agent with lane occupancy and an optional in-progress lane change."""

    LENGTH = VEHICLE_LENGTH

    def __init__(self, vehicle_id, lane, position, speed, spawned_at, vehicle_type="standard"):
        super().__init__(vehicle_id, Route("west", "east"), position, speed, 32.0,
                         vehicle_type=vehicle_type, spawned_at=spawned_at)
        self.lane = lane
        self.speed = speed
        self.target_lane = None
        self.change_start = position
        self.change_end = position
        self.pass_candidate = None
        self.pass_candidate_since = 0.0
        self.lane_ready_at = 0.0
        self.pass_cleared = False
        self.eligible_since = None
        self.retry_at = 0.0
        self.merge_since = None
        self.passing = None
        self.decision = "Cruising"
        self.hard_braking = False

    def pose(self):
        if self.lane == "ramp":
            return ramp_pose(self.position)
        if self.target_lane:
            return curve_segment(self.position, self.change_start, self.change_end,
                                 LANE_CENTERS[self.lane], LANE_CENTERS[self.target_lane])
        return LANE_CENTERS[self.lane], 0.0

    @property
    def occupied_lanes(self):
        return (self.lane, self.target_lane) if self.target_lane else (self.lane,)


class HighwaySimulation:
    """Run a one-way highway with a finite ramp and a common safety policy."""

    def __init__(self, seed=42, density="steady", v2v_enabled=True, *, policy=None):
        if policy is not None and not v2v_enabled:
            raise ValueError("Learned merge cooperation requires V2V")
        self.seed = seed
        self.run_id = 0
        self.density = density
        self.v2v_enabled = v2v_enabled
        self.paused = False
        self.speed = 1.0
        self.sim_time = 0.0
        self._remainder = 0.0
        self.vehicles = []
        self.bus = MessageBus()
        self.requests = {}
        self.gap_offers = {}
        self.emergency_yields = {}
        self.last_emergency_response = None
        self.events = deque(maxlen=32)
        self._rng = {lane: random.Random(seed * 31 + index) for index, lane in enumerate(LANES)}
        self._arrivals = dict(zip(LANES, (0.0, 1.0, 3.0)))
        self._queues = {lane: deque() for lane in LANES}
        self._collision_pairs = set()
        self._next_id = 1
        self.policy = policy
        self.merge_action = 0
        self._policy_tick = 0
        self._offer_context = NO_GAP_DECISION
        self.metrics = dict(
            ramp_arrivals=0, merges=0, merge_delay_sum=0.0, exited=0,
            hard_brakes=0, collisions=0, lane_changes=0, overtakes=0,
            messages=0, expired_requests=0, revoked_grants=0,
            emergency_dispatched=0, emergency_completed=0, emergency_yields=0,
            emergency_response_sum=0.0,
        )

    def advance(self, elapsed):
        self._remainder += elapsed
        steps = int((self._remainder + 1e-9) / STEP)
        self._remainder -= steps * STEP
        for _ in range(steps):
            self.step()

    def step(self, *, arrivals=True):
        if self.policy is not None and self._policy_tick % MERGE_POLICY_TICKS == 0:
            self.merge_action = self.policy.action(*self._offer_context)
        self._policy_tick += 1
        self._offer_context = NO_GAP_DECISION
        self.sim_time += STEP
        if arrivals:
            self._feed_traffic()
        lanes = self._lane_order()
        speed_targets = self._negotiate(lanes)
        self._drive(lanes, speed_targets)
        self._detect_collisions()
        self._finish_changes()
        self._remove_departures()

    def spawn(self, lane, speed, vehicle_type="standard"):
        position = RAMP_START if lane == "ramp" else 0.0
        front = min((v for v in self.vehicles if lane in v.occupied_lanes),
                    key=lambda v: v.position, default=None)
        if front is not None and front.position - position < VEHICLE_LENGTH + 12:
            return None
        vehicle = HighwayVehicle(self._next_id, lane, position, speed, self.sim_time, vehicle_type)
        if front is not None:
            room = front.position - position - VEHICLE_LENGTH - BUMPER_GAP
            entry_speed = math.sqrt(front.speed ** 2 + 2 * APPROACH_DECELERATION * room)
            vehicle.speed = min(speed, entry_speed)
        self._next_id += 1
        self.vehicles.append(vehicle)
        if lane == "ramp":
            self.metrics["ramp_arrivals"] += 1
        if vehicle.is_emergency:
            self.metrics["emergency_dispatched"] += 1
            self._emergency_event(vehicle, f"{vehicle_type.replace('_', ' ').capitalize()} dispatched")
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
    def _gap_is_safe(vehicle, front, rear, *, rear_headway=0.6):
        # Keep a time headway plus room to absorb the relative speed at a
        # comfortable deceleration. The two-lane follower guard stays active
        # throughout the entire maneuver.
        for follower, leader, headway in ((vehicle, front, 0.6), (rear, vehicle, rear_headway)):
            if follower is None or leader is None:
                continue
            gap = leader.position - follower.position - VEHICLE_LENGTH
            closing = max(0.0, follower.speed - leader.speed)
            if gap < BUMPER_GAP + headway * follower.speed + closing ** 2 / 6:
                return False
        return True

    @staticmethod
    def _lane_outlook(vehicle, lane):
        """Estimate the traffic and sustainable speed ahead of the vehicle."""
        count = 0
        attainable = vehicle.desired_speed
        for other in lane:
            distance = other.position - vehicle.position
            if other is vehicle or not 0 <= distance <= PASS_LOOKAHEAD:
                continue
            count += 1
            free_space = max(0.0, distance - VEHICLE_LENGTH - 1.8 * vehicle.speed)
            attainable = min(attainable, other.speed + free_space / 5)
        return count, attainable

    def _pass_leader(self, vehicle, lanes):
        leader, _ = self._neighbors(vehicle, lanes["right"])
        if leader is None or leader.target_lane or vehicle.position < 80:
            return None
        space = leader.position - vehicle.position
        if space > max(24.0, 1.55 * vehicle.speed):
            return None
        right_count, right_speed = self._lane_outlook(vehicle, lanes["right"])
        left_count, attainable = self._lane_outlook(vehicle, lanes["left"])
        benefit = attainable - max(right_speed, leader.speed, leader.desired_speed)
        if left_count >= right_count or benefit < PASS_MIN_SPEED_GAIN:
            return None
        passing_time = (space + VEHICLE_LENGTH + 0.6 * leader.speed) / benefit
        runway = attainable * (passing_time + 2 * LANE_CHANGE_TIME + 1)
        if vehicle.position + runway > ROAD_END - 12:
            return None
        return leader

    def _emergency_corridor(self, lanes):
        """Identify left-lane vehicles that must make room for an approaching responder."""
        self.emergency_yields.clear()
        if not self.v2v_enabled:
            return []
        emergency = [
            v for v in self.vehicles if v.is_emergency and v.lane != "ramp"
            and (v.lane == "left" or v.position + self._lane_change_distance(v) <= ROAD_END)
        ]
        for v in emergency:
            receivers = []
            for other in lanes["left"]:
                if other.is_emergency or other.target_lane or not 0 < other.position - v.position <= RADIO_RANGE:
                    continue
                previous = self.emergency_yields.get(other.vehicle_id)
                if previous is None or previous.position < v.position:
                    self.emergency_yields[other.vehicle_id] = v
                receivers.append(other.vehicle_id)
            if receivers and self.sim_time - v._last_broadcast_time >= EMERGENCY_BEACON_INTERVAL:
                self.bus.broadcast(VehicleMessage(v.agent_id, self.sim_time, MessageType.PRIORITY, {
                    "vehicle_id": v.vehicle_id, "receivers": receivers, "lane": "left",
                }))
                self.metrics["messages"] += 1
                v._last_broadcast_time = self.sim_time
        return emergency

    def _intent(self, v, lanes, vehicles, ramp_head, emergency_corridor):
        if v.lane == "ramp":
            if ramp_head is v and v.position >= RAMP_STOP - RAMP_REQUEST_DISTANCE:
                return "right", "merge", None
        elif v.position + self._lane_change_distance(v) <= ROAD_END:
            if v.is_emergency:
                if v.lane == "right":
                    return "left", "priority", None
                return None, None, None
            if v.vehicle_id in self.emergency_yields:
                return "right", "yield", None
            if self.sim_time < v.lane_ready_at:
                return None, None, None
            if v.lane == "left" and v.passing is not None:
                leader = vehicles.get(v.passing)
                if leader is not None and v.position - leader.position >= VEHICLE_LENGTH + BUMPER_GAP + 0.6 * leader.speed:
                    v.pass_cleared = True
                if v.pass_cleared or leader is None:
                    _, right_speed = self._lane_outlook(v, lanes["right"])
                    _, left_speed = self._lane_outlook(v, lanes["left"])
                    if right_speed >= left_speed - PASS_MIN_SPEED_GAIN / 2:
                        return "right", "return", None
            elif v.lane == "right":
                # Keep the responder's nearby passing corridor free of new joins.
                if any(-RADIO_RANGE / 3 <= v.position - ev.position <= RADIO_RANGE
                       for ev in emergency_corridor):
                    v.pass_candidate = None
                    return None, None, None
                leader = self._pass_leader(v, lanes)
                candidate = leader.vehicle_id if leader else None
                if candidate != v.pass_candidate:
                    v.pass_candidate = candidate
                    v.pass_candidate_since = self.sim_time
                if leader and self.sim_time - v.pass_candidate_since >= PASS_CONFIRM_TIME:
                    return "left", "pass", leader.vehicle_id
        return None, None, None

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

    def _emergency_event(self, vehicle, action):
        self.events.append({
            "time": round(self.sim_time, 2), "vehicle_id": vehicle.vehicle_id,
            "maneuver": "emergency", "lane": vehicle.lane, "action": action,
        })

    def _request_maneuvers(self, lanes, emergency_corridor):
        by_id = {v.vehicle_id: v for v in self.vehicles}
        ramp_head = next((v for v in lanes["ramp"] if not v.target_lane), None)
        # Give priority to the head of a nearby emergency ramp queue. Vehicles
        # already ahead must merge first because the ramp has one lane.
        ramp_priority = next((v.vehicle_id for v in lanes["ramp"]
                              if self.v2v_enabled and ramp_head and v.is_emergency
                              and 0 <= ramp_head.position - v.position <= RADIO_RANGE), None)
        for vehicle in self.vehicles:
            vid = vehicle.vehicle_id
            if vehicle.target_lane:
                continue
            target, kind, pass_target = self._intent(vehicle, lanes, by_id, ramp_head, emergency_corridor)
            priority_for = vehicle.vehicle_id if vehicle.is_emergency else None
            if kind == "merge" and ramp_priority is not None:
                priority_for = ramp_priority
            elif kind == "yield":
                priority_for = self.emergency_yields[vid].vehicle_id
            request = self.requests.get(vid)
            if request is not None:
                if (target, kind, pass_target, priority_for) != (
                    request.target, request.kind, request.pass_target, request.priority_for
                ):
                    self._event(request, "Maneuver cancelled")
                    del self.requests[vid]
                elif self.sim_time - request.created_at >= REQUEST_TTL:
                    self.metrics["expired_requests"] += 1
                    self._event(request, "Request expired")
                    del self.requests[vid]
                    vehicle.retry_at = self.sim_time + (0.0 if priority_for else 0.35)
                    vehicle.decision = "Waiting to retry"
                else:
                    continue

            if target is None:
                vehicle.eligible_since = None
                vehicle.decision = ("Emergency response" if vehicle.is_emergency else
                                    "Passing" if vehicle.passing is not None else "Cruising")
                continue
            if vehicle.eligible_since is None:
                vehicle.eligible_since = self.sim_time
            if kind == "merge" and vehicle.merge_since is None:
                vehicle.merge_since = self.sim_time
            if self.sim_time < vehicle.retry_at:
                continue

            request = Maneuver(vehicle, target, kind, self.sim_time,
                               pass_target=pass_target, priority_for=priority_for)
            self.requests[vid] = request
            self._event(request, "Priority gap requested" if priority_for else
                        "Requested gap" if self.v2v_enabled else "Checking gap", eta=round(request.eta, 2))

    @staticmethod
    def _merge_receiver(request, right_lane):
        # Let traffic that is too close to slow comfortably clear first.
        # The next upstream follower opens the slot at the actual merge entry.
        return next((rear for rear in right_lane
                     if not rear.target_lane and not rear.is_emergency
                     and abs(rear.position - request.vehicle.position) <= RADIO_RANGE
                     and rear.speed ** 2 / (2 * rear.MAX_DECELERATION) <= MERGE_HOLD_POSITION - rear.position + 0.15), None)

    def _gap_offer(self, request, receiver):
        if receiver is None:
            return {}
        intents = self.bus.receive(receiver.agent_id)
        if not any(msg.message_type == MessageType.INTENT and msg.sender_id == request.vehicle.agent_id
                   for msg in intents):
            return {}
        room = max(0.0, MERGE_HOLD_POSITION - receiver.position)
        elapsed = self.sim_time - request.vehicle.merge_since
        approach_speed = math.sqrt(2 * APPROACH_DECELERATION * room)
        # Keep mainline traffic rolling while a normal gap is likely. A
        # persistent ramp request can ask one follower to hold briefly.
        delay = MERGE_HOLD_DELAY
        emergency = request.priority_for is not None or bool(self.emergency_yields)
        if (not emergency and approach_speed < 8.0 and 2.0 <= elapsed < 4.0
                and not any(v.is_emergency and abs(v.position - receiver.position) <= RADIO_RANGE
                            for v in self.vehicles)):
            # Avoid changing timing around a fast receiver or creating an
            # unexpected speed change in front of a close mainline follower.
            close_follower = any("right" in v.occupied_lanes and 0 < receiver.position - v.position < 35
                                 for v in self.vehicles)
            mask = (True, elapsed < MERGE_HOLD_DELAY and receiver.speed <= 6.0,
                    elapsed >= MERGE_HOLD_DELAY and not close_follower)
            vehicle = request.vehicle
            observation = (
                min(elapsed / 5, 1.0), min(room / 20, 1.0),
                vehicle.speed / vehicle.max_speed, receiver.speed / receiver.max_speed,
                min(max(0.0, RAMP_STAGE_STOP - vehicle.position) / 100, 1.0),
                min(len(self._queues["ramp"]) / 8, 1.0),
                min(len(self._queues["right"]) / 8, 1.0),
                min(sum(v.lane == "ramp" for v in self.vehicles) / 8, 1.0),
                min(abs(receiver.position - vehicle.position) / RADIO_RANGE, 1.0),
            )
            self._offer_context = (observation, mask)
            if mask[self.merge_action]:
                delay = MERGE_HOLD_DELAYS[self.merge_action]
        should_hold = request.priority_for is not None or elapsed >= delay
        target_speed = approach_speed if should_hold else max(8.0, approach_speed)
        if target_speed >= receiver.desired_speed:
            return {}
        self.gap_offers[receiver.vehicle_id] = (receiver, target_speed, request)
        receiver.decision = f"Creating gap for V{request.vehicle.vehicle_id}"
        self._message(receiver, MessageType.YIELD, request, speed=round(target_speed, 2))
        return {receiver.vehicle_id: (target_speed, MERGE_HOLD_POSITION if should_hold else math.inf)}

    def _open_priority_gap(self, request, front, rear, speed_targets):
        vehicle = request.vehicle
        if (rear is None or rear.is_emergency or rear.target_lane
                or rear.vehicle_id in speed_targets or rear.vehicle_id in self.emergency_yields
                or rear.vehicle_id not in request.peers
                or not self._gap_is_safe(vehicle, front, None)
                or self._gap_is_safe(vehicle, None, rear)):
            return
        # Ease the receiving follower off the throttle so the slot can grow.
        # The gap still needs a fresh clearance check before either car moves over.
        target = max(8.0, vehicle.speed - 4.0)
        if target >= rear.speed:
            return
        speed_targets[rear.vehicle_id] = (target, math.inf)
        self.gap_offers[rear.vehicle_id] = (rear, target, request)
        rear.decision = f"Creating priority gap for V{request.priority_for}"
        self._message(rear, MessageType.YIELD, request, speed=round(target, 2))

    def _protect_active_merges(self, right_lane, speed_targets):
        for merger, rear in zip(right_lane, right_lane[1:]):
            if (merger.lane != "ramp" or rear.target_lane or rear.is_emergency
                    or merger.position - rear.position > RADIO_RANGE):
                continue
            gap = merger.position - rear.position - VEHICLE_LENGTH
            headway = BUMPER_GAP + MERGE_FOLLOW_BUFFER + MERGE_FOLLOW_HEADWAY * rear.speed
            target = max(0.0, merger.speed + (gap - headway) / 1.5,
                         rear.speed - APPROACH_DECELERATION * STEP)
            existing, limit = speed_targets.get(rear.vehicle_id, (rear.desired_speed, math.inf))
            if target >= existing:
                continue
            request = self.requests[merger.vehicle_id]
            speed_targets[rear.vehicle_id] = (target, limit)
            self.gap_offers[rear.vehicle_id] = (rear, target, request)
            rear.decision = f"Leaving room for V{merger.vehicle_id} to merge"
            self._message(rear, MessageType.YIELD, request, speed=round(target, 2))

    def _negotiate(self, lanes):
        emergency_corridor = self._emergency_corridor(lanes)
        self._request_maneuvers(lanes, emergency_corridor)
        pending = sorted((r for r in self.requests.values() if not r.vehicle.target_lane), key=lambda r: (
            r.priority_for is None, r.granted_at is None, r.kind != "merge",
            r.vehicle.eligible_since, r.vehicle.vehicle_id,
        ))
        merge = next((r for r in pending if r.kind == "merge"
                      and r.vehicle.position >= RAMP_STOP - MERGE_OFFER_DISTANCE), None)
        receiver = None
        if self.v2v_enabled:
            receiver = self._merge_receiver(merge, lanes["right"]) if merge else None
            for r in pending:
                v = r.vehicle
                receivers = list(self._neighbors(v, lanes[r.target]))
                if r is merge and receiver not in receivers:
                    receivers.append(receiver)
                r.peers = tuple(other.vehicle_id for other in receivers
                                if other and abs(other.position - v.position) <= RADIO_RANGE)
                if r.peers:
                    self._message(v, MessageType.INTENT, r, receivers=r.peers,
                                  eta=round(r.eta, 2), priority_vehicle_id=r.priority_for)
        self.gap_offers.clear()
        speed_targets = self._gap_offer(merge, receiver)

        claimed = set()
        for r in pending:
            v = r.vehicle
            front, rear = self._neighbors(v, lanes[r.target])
            gap = (front.vehicle_id if front else None, rear.vehicle_id if rear else None)
            key = (r.target, gap)
            if r.kind == "merge":
                in_window = RAMP_STOP - 19 <= v.position <= RAMP_STAGE_STOP + 1e-6
            else:
                in_window = v.position + self._lane_change_distance(v) <= ROAD_END
            rear_headway = MERGE_REAR_HEADWAY if r.kind == "merge" and self.v2v_enabled else 0.6
            safe = (in_window and key not in claimed
                    and self._gap_is_safe(v, front, rear, rear_headway=rear_headway))
            if r.granted_at is not None:
                if not safe or r.gap != gap or self.sim_time - r.granted_at >= GRANT_TTL:
                    r.granted_at = None
                    r.gap = (None, None)
                    r.grant_peer = None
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
                    peer = next((peer for peer in (rear, front) if peer and peer.vehicle_id in r.peers), None)
                    if peer is not None:
                        r.grant_peer = peer.vehicle_id
                        self._message(peer, MessageType.GRANT, r, receiver=v.vehicle_id, front=gap[0], rear=gap[1])
                    self._event(r, "Gap granted", front=gap[0], rear=gap[1])
                    v.decision = "Gap granted"
                else:
                    self._start_change(r, lanes)
                claimed.add(key)
            else:
                v.decision = "Waiting for gap"
                if self.v2v_enabled and in_window and r.kind in ("priority", "yield"):
                    self._open_priority_gap(r, front, rear, speed_targets)
        if self.v2v_enabled:
            # Keep the actual right-lane follower yielding through lane entry.
            self._protect_active_merges(lanes["right"], speed_targets)
        self.bus.clear_processed()
        return speed_targets

    @staticmethod
    def _lane_change_distance(v):
        return max(28.0, LANE_CHANGE_TIME * v.speed)

    def _start_change(self, r, lanes):
        v = r.vehicle
        if r.kind == "pass":
            v.passing = r.pass_target
            v.pass_cleared = False
        v.target_lane = r.target
        if r.kind == "merge":
            v.change_start, v.change_end = WAIT_LINE, MERGE_END
        else:
            v.change_start = v.position
            v.change_end = v.position + self._lane_change_distance(v)
        v.decision = {
            "merge": "Merging", "pass": "Moving left to pass", "return": "Returning right",
            "priority": "Entering priority lane", "yield": f"Clearing lane for V{r.priority_for}",
        }[r.kind]
        lanes[r.target].append(v)
        lanes[r.target].sort(key=lambda car: (-car.position, car.vehicle_id))
        if r.peers:
            self._message(v, MessageType.PROCEED, r, receivers=r.peers)
        self._event(r, v.decision)

    def _drive(self, lanes, speed_targets):
        leaders = {v.vehicle_id: [] for v in self.vehicles}
        for lane in lanes.values():
            for front, rear in zip(lane, lane[1:]):
                leaders[rear.vehicle_id].append(front)

        rolling_ramp = None
        # Let one uncommitted vehicle use the separated section of the curve.
        for v in lanes["ramp"]:
            if not v.target_lane:
                rolling_ramp = v
                break
            if v.position < RAMP_STAGE_STOP + VEHICLE_LENGTH + BUMPER_GAP:
                break

        for v in sorted(self.vehicles, key=lambda car: (-car.position, car.vehicle_id)):
            before = v.position
            speed_before = v.speed
            offered_speed, limit = speed_targets.get(v.vehicle_id, (v.desired_speed, math.inf))
            target = min(v.desired_speed, offered_speed)
            for front in leaders[v.vehicle_id]:
                space = front.position - before - VEHICLE_LENGTH - BUMPER_GAP
                follow_speed = max(0.0, front.speed + (space - 0.95 * v.speed) * 0.8)
                safe_speed = math.sqrt(front.speed ** 2 + 2 * APPROACH_DECELERATION * max(0.0, space))
                target = min(target, follow_speed, safe_speed)
                limit = min(limit, front.position - VEHICLE_LENGTH - BUMPER_GAP)
            if v.lane == "ramp" and not v.target_lane:
                ramp_stop = RAMP_STAGE_STOP if v is rolling_ramp else RAMP_STOP
                limit = min(limit, ramp_stop)
                stopping_speed = math.sqrt(2 * RAMP_APPROACH_DECELERATION * max(0.0, ramp_stop - before))
                creep_speed = math.sqrt(RAMP_CREEP_SPEED ** 2
                                        + 2 * RAMP_APPROACH_DECELERATION * max(0.0, WAIT_LINE - before))
                target = min(target, stopping_speed, creep_speed)
            v.speed += max(-v.MAX_DECELERATION * STEP, min(v.MAX_ACCELERATION * STEP, target - v.speed))
            v.position = max(before, min(before + v.speed * STEP, limit))
            v.speed = (v.position - before) / STEP
            if (v is rolling_ramp and v.decision == "Waiting for gap"
                    and v.speed > 0 and WAIT_LINE <= v.position < RAMP_STAGE_STOP):
                v.decision = "Creeping toward merge gap"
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
            if v.position < v.change_end:
                continue
            v.lane = v.target_lane
            v.target_lane = None
            v.eligible_since = None
            r = self.requests.pop(v.vehicle_id)
            self.metrics["lane_changes"] += 1
            if r.kind == "merge":
                self.metrics["merges"] += 1
                self.metrics["merge_delay_sum"] += self.sim_time - v.merge_since
                v.lane_ready_at = self.sim_time + PASS_COOLDOWN
                v.decision = "Merge complete"
            elif r.kind == "return":
                self.metrics["overtakes"] += int(v.pass_cleared)
                v.decision = "Overtake complete" if v.pass_cleared else "Returned right"
                v.passing = None
                v.pass_cleared = False
                v.pass_candidate = None
                v.lane_ready_at = self.sim_time + PASS_COOLDOWN
            elif r.kind == "yield":
                self.metrics["emergency_yields"] += 1
                v.passing = None
                v.pass_candidate = None
                v.pass_cleared = False
                v.lane_ready_at = self.sim_time + PASS_COOLDOWN
                v.decision = f"Yielded to V{r.priority_for}"
            elif r.kind == "priority":
                v.decision = "Emergency response"
            else:
                v.lane_ready_at = self.sim_time + 1.0
                v.decision = "Passing"
            self._event(r, v.decision)

    def _remove_departures(self):
        remaining = []
        for v in self.vehicles:
            if v.position < ROAD_END or v.target_lane:
                remaining.append(v)
                continue
            self.metrics["exited"] += 1
            if v.is_emergency:
                response_time = self.sim_time - v.spawned_at
                self.metrics["emergency_completed"] += 1
                self.metrics["emergency_response_sum"] += response_time
                self.last_emergency_response = response_time
                self._emergency_event(v, f"Emergency exit in {response_time:.1f}s")
            self.requests.pop(v.vehicle_id, None)
        self.vehicles = remaining

    def get_metrics(self):
        m = self.metrics
        completed = m["emergency_completed"]
        return {
            **{name: val for name, val in m.items() if not name.endswith("_sum")},
            "emergency_active": m["emergency_dispatched"] - completed,
            "avg_emergency_response": round(m["emergency_response_sum"] / completed, 2) if completed else None,
            "last_emergency_response": (round(self.last_emergency_response, 2)
                                        if self.last_emergency_response is not None else None),
            "merge_success_pct": round(100 * m["merges"] / m["ramp_arrivals"], 1) if m["ramp_arrivals"] else None,
            "avg_merge_delay": round(m["merge_delay_sum"] / m["merges"], 2) if m["merges"] else None,
            "throughput_per_min": round(60 * m["exited"] / self.sim_time, 2) if self.sim_time else 0.0,
        }

    def get_state(self):
        active = {v.vehicle_id: v for v in self.vehicles}
        links = []
        if self.v2v_enabled:
            for request in self.requests.values():
                v = request.vehicle
                for peer in request.peers:
                    other = active.get(peer)
                    if other is None or abs(other.position - v.position) > RADIO_RANGE:
                        continue
                    if peer == request.grant_peer:
                        links.append({"from": peer, "to": v.vehicle_id, "kind": "grant"})
                    elif not v.target_lane:
                        links.append({"from": v.vehicle_id, "to": peer, "kind": "intent"})
        links.extend({"from": rear.vehicle_id, "to": r.vehicle.vehicle_id, "kind": "yield"}
                     for rear, _, r in self.gap_offers.values()
                     if rear.vehicle_id in active and r.vehicle.vehicle_id in active)
        links.extend({"from": ev.vehicle_id, "to": other_id, "kind": "priority"}
                     for other_id, ev in self.emergency_yields.items()
                     if other_id in active and ev.vehicle_id in active)
        return {
            "scenario": "highway",
            "run_id": self.run_id,
            "sim_time": round(self.sim_time, 2),
            "geometry": {"length": ROAD_END, "ramp_path": RAMP_PATH, "lane_centers": LANE_CENTERS,
                         "wait_line": WAIT_LINE, "merge_end": MERGE_END, "vehicle_length": VEHICLE_LENGTH},
            "control": {"paused": self.paused, "speed": self.speed, "seed": self.seed,
                        "density": self.density, "v2v_enabled": self.v2v_enabled,
                        "learned_merge": self.policy is not None},
            "metrics": {**self.get_metrics(), "merge_delay_sum": self.metrics["merge_delay_sum"]},
            "events": list(self.events),
            "links": links,
            "requests": [
                {"id": v.vehicle_id, "kind": r.kind, "target": r.target, "eta": round(r.eta, 1),
                 "priority_for": r.priority_for,
                 "state": "changing" if v.target_lane else "granted" if r.granted_at is not None else "requested"}
                for r in self.requests.values() for v in (r.vehicle,)
            ],
            "vehicles": [
                {"id": v.vehicle_id, "lane": v.lane, "target": v.target_lane,
                 "position": round(v.position, 3), "lateral": round(lateral, 4), "slope": round(slope, 4),
                 "speed": round(v.speed, 1), "decision": v.decision, "vehicle_type": v.vehicle_type,
                 "origin": "ramp" if v.merge_since is not None or v.lane == "ramp" else "mainline"}
                for v in self.vehicles for lateral, slope in (v.pose(),)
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
