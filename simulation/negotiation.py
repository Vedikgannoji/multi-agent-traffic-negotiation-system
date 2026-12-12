"""
negotiation.py - V2V Negotiation Layer (Phase 2 Stage 4).

Provides cooperative decision making between vehicles approaching the
intersection from conflicting corridors.

Lane leaders reserve access in priority order. Route conflicts are held
until physical clearance. ETA and intent are shared as advisory telemetry.
In Pure V2V mode this shared simulator engine controls crossing admission.
"""

import sys
import math
from pathlib import Path

try:
    from simulation.vehicle import VehicleAgent, AgentState, VehicleState
    from simulation.communication import VehicleMessage, MessageType
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent))
    from vehicle import VehicleAgent, AgentState, VehicleState
    from communication import VehicleMessage, MessageType


# ── Configuration ─────────────────────────────────────────────────────────────
NEGOTIATION_RANGE = 100.0      # Only negotiate with vehicles within this distance
                                # of the intersection center (metres)
CONFLICT_RANGE    = 120.0      # Maximum distance between two vehicles to be
                                # considered a conflicting pair (metres)

# Priority weights (must sum to 1.0)
WEIGHT_WAIT_TIME  = 0.40       # Longer wait → higher priority
WEIGHT_DISTANCE   = 0.35       # Closer to intersection → higher priority
WEIGHT_QUEUE_POS  = 0.25       # Earlier in queue → higher priority

# Normalisation constants
MAX_WAIT_TIME     = 30.0       # seconds — cap for normalisation
MAX_DISTANCE      = 100.0      # metres — max meaningful distance
MAX_QUEUE_POS     = 10         # queue depth cap for normalisation


class NegotiationEngine:
    """
    Cooperative negotiation layer for V2V-enabled autonomous vehicles.

    Called once per simulation tick. Evaluates cross-corridor conflicts,
    computes deterministic priority scores, and assigns YIELD/PROCEED
    outcomes.

    In Pure V2V mode, yield locks directly control vehicle motion.
    Yield locks are EVENT-DRIVEN: once assigned, they persist until
    the winning vehicle physically clears the intersection.
    """

    def __init__(self):
        # Cumulative statistics
        self.negotiations_initiated: int = 0
        self.successful_negotiations: int = 0
        self.yield_decisions: int = 0

        # Observability and metrics
        self.active_negotiations: dict = {}
        self.message_console_log: list = []
        self.total_negotiation_duration: float = 0.0
        self.completed_negotiation_count: int = 0

        # ── Yield Locks (event-driven persistence) ────────────────────────────
        # Maps yielding_vehicle_id → {
        #   "winner_id": int,          # vehicle that won the negotiation
        #   "lock_time": float,        # simulation time when lock was acquired
        # }
        # A locked vehicle MUST remain stopped. The lock is released only when
        # the winner has physically cleared the intersection.
        self.yield_locks: dict = {}

        # V2V Conflict-Aware confirmed reservations and live debug edges
        self.confirmed_reservations: dict = {}
        self.conflict_edges: list = []

    def reset(self):
        """Reset all negotiation statistics."""
        self.negotiations_initiated = 0
        self.successful_negotiations = 0
        self.yield_decisions = 0
        self.active_negotiations.clear()
        self.message_console_log.clear()
        self.total_negotiation_duration = 0.0
        self.completed_negotiation_count = 0
        self.yield_locks.clear()
        self.confirmed_reservations.clear()
        self.conflict_edges.clear()

    def _add_log(self, text: str, timestamp: float):
        self.message_console_log.append({
            "timestamp": round(timestamp, 2),
            "text": text
        })
        if len(self.message_console_log) > 50:
            self.message_console_log.pop(0)

    # ══════════════════════════════════════════════════════════════════════════
    # YIELD LOCK MANAGEMENT
    # ══════════════════════════════════════════════════════════════════════════

    def clear_control_state(self, vehicles, current_time):
        """Cancel outstanding decisions on a mode change."""
        for pair in list(self.active_negotiations):
            self._close_session(pair, current_time, successful=False)
        self.confirmed_reservations.clear()
        self.yield_locks.clear()
        self.conflict_edges.clear()
        for vehicle in vehicles:
            self._clear_decision(vehicle)
            vehicle.yielding_visual_timer = 0.0
            vehicle.has_grant = False

    @staticmethod
    def _clear_decision(vehicle):
        if vehicle.v2v_yield_locked:
            vehicle.yielding_visual_timer = 0.0
        vehicle.v2v_yield_locked = False
        vehicle.v2v_yield_partner_id = None
        vehicle.negotiation_outcome = None
        vehicle.negotiation_partner_id = None
        vehicle.reservation_state = "NONE"
        vehicle.reservation_entry_time = 0.0
        vehicle.reservation_exit_time = 0.0
        vehicle.conflict_group = []
        vehicle.negotiating_with = []
        vehicle.reason_for_yield = ""

    def _close_session(self, pair, current_time, successful):
        record = self.active_negotiations.pop(pair)
        self.completed_negotiation_count += 1
        self.total_negotiation_duration += current_time - record["start_time"]
        self.successful_negotiations += int(successful)

    def admission_options(self, vehicles, intersection, priority_vehicle):
        """Return lane leaders whose new reservations an external policy may request."""
        by_id = {v.vehicle_id: v for v in vehicles}
        committed, reserved, candidates, automatic = self._admission_state(
            by_id, intersection, priority_vehicle, external=True,
        )
        blockers = committed | reserved
        return {
            vehicle.route.source: vehicle for vehicle in candidates
            if vehicle is not automatic and vehicle.vehicle_id not in blockers
            and self._blocking_vehicle(vehicle, blockers, priority_vehicle, automatic, intersection) is None
        }

    def _admission_state(self, by_id, intersection, priority_vehicle, *, external):
        committed = {}
        leaders = {}
        for vid, vehicle in by_id.items():
            distance = intersection.get_distance_to_stop_line(vehicle)
            if distance < 0:
                if not intersection.is_clear_for_admission(vehicle):
                    committed[vid] = vehicle
                continue
            direction = vehicle.route.source
            if direction not in leaders or distance < leaders[direction][0]:
                leaders[direction] = (distance, vehicle)

        reserved = {}
        for vid in self.confirmed_reservations:
            vehicle = by_id.get(vid)
            if vehicle is None or vehicle.state == VehicleState.COLLIDED:
                continue
            if intersection.is_clear_for_admission(vehicle) or vid in intersection.granted_vehicle_ids:
                continue
            if (priority_vehicle is not None and vid not in committed
                    and intersection.paths_conflict(vehicle.route, priority_vehicle.route)):
                continue
            reserved[vid] = vehicle

        candidates = self._get_candidates((v for _, v in leaders.values()), intersection)
        automatic = None
        if external and priority_vehicle is not None:
            automatic = next((v for v in candidates if v.route.source == priority_vehicle.route.source), None)
        return committed, reserved, candidates, automatic

    @staticmethod
    def _blocking_vehicle(vehicle, blockers, priority_vehicle, automatic, intersection):
        for other in blockers.values():
            if intersection.paths_conflict(vehicle.route, other.route):
                return other
        for other in (priority_vehicle, automatic):
            if other is not None and intersection.paths_conflict(vehicle.route, other.route):
                return other
        return None

    def evaluate(self, vehicles: list, intersection, message_bus=None,
                 current_time: float = 0.0, priority_vehicle=None, *, admit_ids=None):
        """Allocate conflict-free reservations to lane leaders.

        ETA is advisory. A conflicting approach stays blocked while a
        reservation owner is live or a vehicle occupies the protected segment.
        When admit_ids is supplied, only those requests and automatic emergency
        service can create new reservations.
        """
        by_id = {v.vehicle_id: v for v in vehicles}
        previous_locks = self.yield_locks.copy()
        self.yield_locks.clear()
        self.conflict_edges = []

        committed, reserved, candidates, automatic = self._admission_state(
            by_id, intersection, priority_vehicle, external=admit_ids is not None,
        )
        blockers = committed | reserved
        for vid in list(self.confirmed_reservations):
            if vid not in reserved:
                self.confirmed_reservations.pop(vid)

        for pair, session in list(self.active_negotiations.items()):
            winner_id = session["winner"]
            winner = by_id.get(winner_id)
            loser = by_id.get(session["yielding"])
            if winner is None or loser is None or any(
                v.state == VehicleState.COLLIDED for v in (winner, loser)
            ):
                self._close_session(pair, current_time, successful=False)
            elif intersection.is_in_intersection(winner) or intersection.is_fully_clear(winner):
                self._close_session(pair, current_time, successful=True)
            elif (winner_id not in self.confirmed_reservations
                  and winner_id not in committed
                  and winner_id not in intersection.granted_vehicle_ids):
                self._close_session(pair, current_time, successful=False)

        previous_outcomes = {
            v.vehicle_id: (v.negotiation_outcome, v.negotiation_partner_id)
            for v in vehicles
        }
        for vehicle in vehicles:
            self._clear_decision(vehicle)
            if vehicle.vehicle_id in self.confirmed_reservations:
                reservation = self.confirmed_reservations[vehicle.vehicle_id]
                vehicle.reservation_state = "CONFIRMED"
                vehicle.reservation_entry_time = reservation["entry_time"]
                vehicle.reservation_exit_time = reservation["exit_time"]
                vehicle.negotiation_outcome, vehicle.negotiation_partner_id = (
                    previous_outcomes[vehicle.vehicle_id]
                )

        for vehicle in vehicles:
            if vehicle.state == VehicleState.COLLIDED or intersection.is_fully_clear(vehicle):
                continue
            vehicle.negotiation_priority = self._calculate_priority(vehicle, intersection)
            distance = max(0.0, intersection.get_distance_to_stop_line(vehicle))
            ref_speed = max(vehicle.current_speed, vehicle.desired_speed, 1.0)
            vehicle.estimated_entry_time = current_time + distance / ref_speed
            vehicle.estimated_exit_time = vehicle.estimated_entry_time + (intersection.size + 30.0) / ref_speed

        priority_source = priority_vehicle.route.source if priority_vehicle else None
        candidates.sort(key=lambda v: (
            v.route.source != priority_source,
            not v.is_emergency,
            -v.negotiation_priority,
            v.vehicle_id,
        ))
        for v in candidates:
            vid = v.vehicle_id
            partners = [
                other.vehicle_id for other in candidates
                if other is not v and intersection.paths_conflict(v.route, other.route)
            ]
            v.conflict_group = sorted([vid, *partners])
            v.negotiating_with = sorted(partners)
            self.conflict_edges.extend([vid, other] for other in partners if vid < other)
            if vid in blockers:
                continue

            winner = self._blocking_vehicle(v, blockers, priority_vehicle, automatic, intersection)
            if winner is None:
                if admit_ids is not None and vid not in admit_ids and v is not automatic:
                    continue
                v.reservation_state = "CONFIRMED"
                v.reservation_entry_time = v.estimated_entry_time
                v.reservation_exit_time = v.estimated_exit_time
                self.confirmed_reservations[vid] = {
                    "entry_time": v.reservation_entry_time,
                    "exit_time": v.reservation_exit_time,
                    "route": v.route,
                }
                blockers[vid] = v
                if partners:
                    v.negotiation_outcome = "PROCEED"
                    v.negotiation_partner_id = str(partners[0])
                continue

            winner_id = winner.vehicle_id
            v.negotiation_outcome = "YIELD"
            v.negotiation_partner_id = str(winner_id)
            v.reason_for_yield = (
                "Emergency approach has priority" if winner_id not in blockers
                else f"Conflicting reservation or occupancy for V{winner_id}"
            )
            v.v2v_yield_locked = True
            v.v2v_yield_partner_id = winner_id
            lock = previous_locks.get(vid)
            if lock is None or lock["winner_id"] != winner_id:
                lock = {"winner_id": winner_id, "lock_time": current_time}
                self.yield_decisions += 1
            self.yield_locks[vid] = lock
            if v.agent_state in (AgentState.NEGOTIATING, AgentState.APPROACHING, AgentState.WAITING):
                v._transition_to(AgentState.YIELDING)
                v.yielding_visual_timer = 1.5

            # An occupancy hold can begin after the winner has entered. Only
            # count a negotiation when it happens before the winner commits.
            pair = frozenset((vid, winner_id))
            if winner_id in self.confirmed_reservations and winner_id not in committed:
                if pair not in self.active_negotiations:
                    self._open_session(v, winner, pair, message_bus, current_time)

        if message_bus is not None:
            changed = [
                v for v in candidates
                if previous_outcomes[v.vehicle_id] != (v.negotiation_outcome, v.negotiation_partner_id)
            ]
            self._broadcast_outcomes(changed, message_bus, current_time)

    def _open_session(self, yielder, winner, pair, message_bus, current_time):
        self.negotiations_initiated += 1
        self.active_negotiations[pair] = {
            "vehicle_a": winner.vehicle_id,
            "vehicle_b": yielder.vehicle_id,
            "start_time": current_time,
            "winner": winner.vehicle_id,
            "yielding": yielder.vehicle_id,
            "priority_a": winner.negotiation_priority,
            "priority_b": yielder.negotiation_priority,
        }
        for sender, receiver in ((winner, yielder), (yielder, winner)):
            if message_bus is not None:
                message = VehicleMessage(
                    sender.agent_id, current_time, MessageType.INTENT,
                    {"partner_id": receiver.agent_id, "intent": sender.agent_state.value,
                     "destination": sender.route.destination, "eta": sender.estimated_entry_time},
                )
                message_bus.broadcast(message)
                sender.message_outbox.append(message)
            self._add_log(
                f"Vehicle {sender.vehicle_id} → Vehicle {receiver.vehicle_id} · "
                f"INTENT {sender.agent_state.value.upper()} · ETA {max(0, sender.estimated_entry_time - current_time):.1f}s",
                current_time,
            )
        self._add_log(f"Vehicle {yielder.vehicle_id} yielding to Vehicle {winner.vehicle_id}", current_time)
        self._add_log(f"Vehicle {winner.vehicle_id} cleared to proceed", current_time)

    def _get_candidates(self, vehicles, intersection) -> list:
        """
        Return vehicles eligible for negotiation:
          - Within NEGOTIATION_RANGE of intersection center
          - Not already crossing, exited, or collided
          - Not holding a grant (reservation system already decided)
          - Not already crossed/cleared/moving away
        """
        cx = intersection.center_x
        cy = intersection.center_y
        candidates = []

        for v in vehicles:
            # Skip terminal or committed states, and already crossed states
            if v.state == VehicleState.COLLIDED or v.agent_state in (
                AgentState.CROSSING, AgentState.EXITED, AgentState.COLLIDED
            ):
                continue

            # Skip vehicles that have cleared the intersection
            if getattr(v, "has_exited_intersection", False):
                continue

            # Skip vehicles that are physically past the center of the intersection
            if hasattr(v, "is_past_intersection") and v.is_past_intersection(cx, cy):
                continue

            # Skip vehicles with active grants
            if v.vehicle_id in intersection.granted_vehicle_ids:
                continue

            # Distance check
            if v.route.source in ("north", "south"):
                dist = abs(v.position - cy)
            else:
                dist = abs(v.position - cx)

            if dist <= NEGOTIATION_RANGE:
                candidates.append(v)

        return candidates

    # ══════════════════════════════════════════════════════════════════════════
    # CONFLICT DETECTION
    # ══════════════════════════════════════════════════════════════════════════

    def _detect_conflicts(self, candidates: list, intersection) -> list:
        """
        Detect pairs of vehicles from conflicting corridors (NS vs EW).
        Same-corridor vehicles do not conflict at a 4-way intersection.

        Skips pairs where either vehicle already has a yield lock (already
        resolved — no re-negotiation until the lock is released).

        Returns: list of (vehicle_a, vehicle_b) tuples.
        """
        conflicts = []

        n = len(candidates)
        for i in range(n):
            for j in range(i + 1, n):
                va = candidates[i]
                vb = candidates[j]

                # Skip only if BOTH vehicles are already yield-locked
                if va.v2v_yield_locked and vb.v2v_yield_locked:
                    continue

                # Only cross-corridor pairs conflict
                if not intersection.paths_conflict(va.route, vb.route):
                    continue  # Same corridor — no conflict

                # Distance check between the two vehicles
                va_x, va_y = va.get_2d_position(
                    intersection.center_x, intersection.center_y
                )
                vb_x, vb_y = vb.get_2d_position(
                    intersection.center_x, intersection.center_y
                )
                dist = math.sqrt((va_x - vb_x) ** 2 + (va_y - vb_y) ** 2)

                if dist <= CONFLICT_RANGE:
                    conflicts.append((va, vb))

        return conflicts

    # ══════════════════════════════════════════════════════════════════════════
    # PRIORITY CALCULATION
    # ══════════════════════════════════════════════════════════════════════════

    def _calculate_priority(self, vehicle: VehicleAgent,
                            intersection) -> float:
        """
        Deterministic priority score in [0.0, 1.0].

        Factors:
          - Wait time (40%): longer wait → higher priority
          - Distance (35%): closer to intersection → higher priority
          - Queue position (25%): earlier in queue → higher priority

        All factors are normalised to [0, 1] before weighting.
        """
        # ── Wait time component ───────────────────────────────────────────────
        wait_norm = min(vehicle.waiting_time / MAX_WAIT_TIME, 1.0)

        # ── Distance component ────────────────────────────────────────────────
        cx = intersection.center_x
        cy = intersection.center_y
        if vehicle.route.source in ("north", "south"):
            raw_dist = abs(vehicle.position - cy)
        else:
            raw_dist = abs(vehicle.position - cx)
        dist_norm = 1.0 - min(raw_dist / MAX_DISTANCE, 1.0)  # invert: closer = higher

        # ── Queue position component ──────────────────────────────────────────
        direction = vehicle.route.source
        queue = intersection.queues.get(direction)
        if queue and vehicle in queue:
            # Index 0 = front of queue = highest priority
            idx = list(queue).index(vehicle)
            queue_norm = 1.0 - min(idx / MAX_QUEUE_POS, 1.0)
        else:
            queue_norm = 0.5  # Not in queue — neutral

        # ── Weighted sum ──────────────────────────────────────────────────────
        priority = (WEIGHT_WAIT_TIME * wait_norm +
                    WEIGHT_DISTANCE  * dist_norm +
                    WEIGHT_QUEUE_POS * queue_norm)

        return 1.0 if vehicle.is_emergency else round(priority, 4)

    # ══════════════════════════════════════════════════════════════════════════
    # V2V MESSAGE BROADCASTING
    # ══════════════════════════════════════════════════════════════════════════

    def _broadcast_outcomes(self, candidates: list, message_bus,
                            current_time: float):
        """Broadcast PRIORITY, YIELD, and PROCEED messages for resolved vehicles."""
        for v in candidates:
            if v.negotiation_outcome is None:
                continue

            # Send priority announcement
            priority_msg = VehicleMessage(
                sender_id=v.agent_id,
                timestamp=current_time,
                message_type=MessageType.PRIORITY,
                payload={
                    "priority_score": v.negotiation_priority,
                    "outcome": v.negotiation_outcome,
                    "partner_id": v.negotiation_partner_id
                }
            )
            message_bus.broadcast(priority_msg)
            v.message_outbox.append(priority_msg)

            # Send specific outcome message
            if v.negotiation_outcome == "YIELD":
                outcome_msg = VehicleMessage(
                    sender_id=v.agent_id,
                    timestamp=current_time,
                    message_type=MessageType.YIELD,
                    payload={
                        "yielding_to": v.negotiation_partner_id,
                        "priority_score": v.negotiation_priority
                    }
                )
                message_bus.broadcast(outcome_msg)
                v.message_outbox.append(outcome_msg)
            elif v.negotiation_outcome == "PROCEED":
                outcome_msg = VehicleMessage(
                    sender_id=v.agent_id,
                    timestamp=current_time,
                    message_type=MessageType.PROCEED,
                    payload={
                        "proceeding_over": v.negotiation_partner_id,
                        "priority_score": v.negotiation_priority
                    }
                )
                message_bus.broadcast(outcome_msg)
                v.message_outbox.append(outcome_msg)

    # ══════════════════════════════════════════════════════════════════════════
    # STATISTICS
    # ══════════════════════════════════════════════════════════════════════════

    def get_stats(self) -> dict:
        """Return negotiation statistics."""
        return {
            "negotiations_initiated": self.negotiations_initiated,
            "successful_negotiations": self.successful_negotiations,
            "yield_decisions": self.yield_decisions,
        }
