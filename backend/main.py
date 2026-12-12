"""
Backend API for 4-way intersection traffic simulation.
Runs the simulation with strict coordination and reduced vehicle count.
Includes comprehensive testing and control endpoints.
"""

import sys
import math
from contextlib import asynccontextmanager
import threading
import time
from pathlib import Path
from typing import Literal, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Add parent directory to path so we can import simulation modules
sys.path.insert(0, str(Path(__file__).parent.parent))

from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager
from simulation.direction import Direction
from simulation.highway import HighwaySimulation, compare_highway_modes
from simulation.rl_benchmark import compare_baselines
from simulation.rl_highway import compare_highway_policy
from simulation.rl_intersection import LiveIntersectionPolicy
from simulation.rl_runtime import load_policy

# --- Global simulation state ---
intersection = FourWayIntersection(center_x=250.0, center_y=250.0, size=40.0)
manager = FourWayTrafficManager(intersection, road_length=500.0)
simulation_lock = threading.Lock()
simulation_running = False
simulation_paused = False
intersection_ppo = None
highway = HighwaySimulation()
active_scenario = "intersection"

# Configuration - reduced for better visibility and control
TARGET_VEHICLE_COUNT = 4  # Default target
MAX_VEHICLE_COUNT = 30    # Maximum allowed (for stress testing)

# Simulation speed control (1x, 2x, 4x)
simulation_speed = 1.0  # Default 1x speed

# --- FastAPI app ---
@asynccontextmanager
async def lifespan(_app):
    global simulation_running
    simulation_running = True
    thread = threading.Thread(target=simulation_loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        simulation_running = False
        thread.join()

app = FastAPI(title="Multi-Agent Traffic Simulation API", lifespan=lifespan)

# Enable CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify your frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# --- Request/Response Models ---
class SpawnRequest(BaseModel):
    """Request model for manual vehicle spawning."""
    destination: Optional[str] = None  # Optional specific destination
    vehicle_type: Literal["standard", "ambulance", "fire_truck", "police"] = "standard"

class VehicleCountRequest(BaseModel):
    """Request model for updating vehicle count limits."""
    target_count: int
    max_count: Optional[int] = None
class SimulationSpeedRequest(BaseModel):
    """Request model for simulation speed control."""
    speed: float  # 1.0 = normal, 2.0 = 2x, 4.0 = 4x

class ControlModeRequest(BaseModel):
    """Request model for updating simulation control mode."""
    mode: str  # "assisted", "pure_v2v", or "ppo"

class ScenarioRequest(BaseModel):
    scenario: Literal["intersection", "highway"]


class HighwayRunRequest(BaseModel):
    seed: int = Field(42, ge=0, le=999999)
    density: Literal["light", "steady", "dense"] = "steady"
    v2v_enabled: bool = True
    learned_merge: bool = False


class IntersectionCompareRequest(BaseModel):
    seed: int = Field(42, ge=0, le=999999)
    traffic: Literal["balanced", "directional", "dense", "emergency"] = "balanced"


class HighwayControlRequest(BaseModel):
    paused: bool | None = None
    speed: float | None = Field(None, ge=0.25, le=16, allow_inf_nan=False)


class HighwaySpawnRequest(BaseModel):
    lane: Literal["right", "left", "ramp"]
    speed: float | None = Field(None, ge=5, le=30, allow_inf_nan=False)
    vehicle_type: Literal["standard", "ambulance", "fire_truck", "police"] = "standard"


# --- Simulation thread ---
def simulation_loop():
    """
    Background simulation loop.
    Ticks at a target frequency of 60 Hz.
    Dynamically tracks real elapsed time (real_dt) between ticks and scales it by
    simulation_speed to ensure precise simulation movement speed even with Windows
    scheduler/timer sleeping latency.
    """
    global simulation_running, simulation_paused, TARGET_VEHICLE_COUNT

    TICK_HZ   = 60          # target tick rate - increased from 10 Hz for smooth movement
    TICK_SEC  = 1.0 / TICK_HZ

    last_tick_time = time.monotonic()
    while simulation_running:
        tick_start = time.monotonic()
        real_dt = tick_start - last_tick_time
        last_tick_time = tick_start

        # Cap real_dt at a safe maximum (e.g. 0.1s) to prevent huge jumps if thread is suspended
        real_dt = min(real_dt, 0.1)

        with simulation_lock:
            if active_scenario == "highway":
                if not highway.paused:
                    highway.advance(real_dt * highway.speed)
            elif not simulation_paused:
                # dt = real elapsed time × speed multiplier
                if intersection_ppo is None:
                    manager.update(dt=real_dt * simulation_speed)
                else:
                    intersection_ppo.advance(manager, real_dt * simulation_speed)

                # Auto-spawn to maintain target count (one attempt per tick)
                if len(manager.vehicles) < min(TARGET_VEHICLE_COUNT, MAX_VEHICLE_COUNT):
                    manager.spawn_vehicle()

        # Sleep for the remainder of the tick
        elapsed = time.monotonic() - tick_start
        sleep_for = max(0.0, TICK_SEC - elapsed)
        if sleep_for > 0:
            time.sleep(sleep_for)


@app.get("/")
def home():
    return {
        "message": "4-Way Intersection Traffic Simulation Running",
        "type": "fourway",
        "mode": "path_based_reservation",
        "target_vehicles": TARGET_VEHICLE_COUNT,
        "max_vehicles": MAX_VEHICLE_COUNT,
        "features": [
            "Path-based trajectory reservation",
            "Comprehensive conflict matrix",
            "Reservation lifecycle management",
            "Conflict-aware crossing admission and collision monitoring"
        ],
        "endpoints": {
            "/traffic/state": "Get current traffic state",
            "/traffic/info": "Get road configuration",
            "/intersection/state": "Get intersection state"
        }
    }


@app.get("/simulation/state")
def get_simulation_state():
    """Return the intersection snapshot, even while another scenario is active."""
    with simulation_lock:
        return _intersection_snapshot()


def _intersection_snapshot():
    vehicles_state = manager.get_state()
    intersection_state = intersection.get_state()
    safety_stats = manager.get_safety_stats()
    agent_state_counts = manager.get_agent_state_counts()
    v2v_stats = manager.get_v2v_stats()
    emergency = manager.get_emergency_stats()
    conflict_edges = list(manager.negotiation_engine.conflict_edges)
    v2v_log = list(manager.negotiation_engine.message_console_log)
    run_id = manager.run_id
    sim_time = manager._sim_time
    timestamp = time.time()

    # Format active negotiations list
    active_neg_list = []
    for key, data in manager.negotiation_engine.active_negotiations.items():
        active_neg_list.append({
            "vehicle_a": data["vehicle_a"],
            "vehicle_b": data["vehicle_b"],
            "priority_a": round(data["priority_a"], 2),
            "priority_b": round(data["priority_b"], 2),
            "winner": data.get("winner"),
            "yielding": data.get("yielding"),
            "age": round(manager._sim_time - data["start_time"], 2)
        })

    control_status = {
        "running":               simulation_running,
        "paused":                simulation_paused,
        "speed":                 simulation_speed,
        "target_vehicle_count":  TARGET_VEHICLE_COUNT,
        "max_vehicle_count":     MAX_VEHICLE_COUNT,
        "current_vehicle_count": len(manager.vehicles),
        "total_spawned":         manager.total_spawned,
        "control_mode":          "ppo" if intersection_ppo is not None else manager.control_mode,
        "ppo_available":         load_policy("intersection") is not None,
    }

    return {
        "vehicles": vehicles_state,
        "intersection": intersection_state,
        "safety": safety_stats,
        "agent_states": agent_state_counts,
        "control": control_status,
        "v2v": v2v_stats,
        "active_negotiations": active_neg_list,
        "conflict_edges": conflict_edges,
        "v2v_links": manager.get_v2v_links(),
        "v2v_log": v2v_log,
        "emergency": emergency,
        "sim_time": sim_time,
        "run_id": run_id,
        "timestamp": timestamp
    }



@app.get("/dashboard/state")
def get_dashboard_state():
    with simulation_lock:
        if active_scenario == "highway":
            return _highway_snapshot()
        return {"scenario": "intersection", **_intersection_snapshot()}


@app.post("/control/scenario")
def select_scenario(request: ScenarioRequest):
    global active_scenario
    with simulation_lock:
        active_scenario = request.scenario
        return {"scenario": active_scenario}


@app.get("/highway/state")
def get_highway_state():
    with simulation_lock:
        return _highway_snapshot()


def _highway_snapshot():
    snapshot = highway.get_state()
    snapshot["control"]["ppo_available"] = load_policy("highway") is not None
    return snapshot


@app.post("/highway/run")
def start_highway_run(request: HighwayRunRequest):
    global highway
    with simulation_lock:
        if request.learned_merge and not request.v2v_enabled:
            raise HTTPException(status_code=400, detail="Learned merge cooperation requires V2V.")
        policy = load_policy("highway") if request.learned_merge else None
        if request.learned_merge and policy is None:
            raise HTTPException(status_code=503, detail="Highway PPO checkpoint is unavailable.")
        fresh_run = HighwaySimulation(request.seed, request.density, request.v2v_enabled, policy=policy)
        fresh_run.speed = highway.speed
        fresh_run.run_id = highway.run_id + 1
        highway = fresh_run
        return _highway_snapshot()


@app.post("/highway/control")
def update_highway_control(request: HighwayControlRequest):
    with simulation_lock:
        if request.paused is not None:
            highway.paused = request.paused
        if request.speed is not None:
            highway.speed = request.speed
        return highway.get_state()["control"]


@app.post("/highway/spawn")
def spawn_highway_vehicle(request: HighwaySpawnRequest):
    with simulation_lock:
        speed = request.speed if request.speed is not None else (22.0 if request.vehicle_type == "standard" else 29.0)
        vehicle = highway.spawn(request.lane, speed, request.vehicle_type)
        if vehicle is None:
            raise HTTPException(status_code=409, detail="Wait for the selected entry lane to clear.")
        return {"id": vehicle.vehicle_id, "vehicle_type": vehicle.vehicle_type}


@app.post("/highway/compare")
def compare_highway(request: HighwayRunRequest):
    policy = load_policy("highway")
    if policy is None:
        return compare_highway_modes(request.seed, request.density)
    comparison = compare_highway_policy(request.density, request.seed, 120, policy)
    return {"seed": request.seed, "density": request.density, "duration": 120, **comparison["controllers"]}


@app.post("/intersection/compare")
def compare_intersection(request: IntersectionCompareRequest):
    return compare_baselines(request.traffic, request.seed, 120, policy=load_policy("intersection"))


@app.get("/traffic/state")
def get_traffic_state():
    """Return current positions of all vehicles."""
    with simulation_lock:
        state = manager.get_state()
    
    return {
        "vehicles": state,
        "timestamp": time.time()
    }


@app.get("/traffic/info")
def get_traffic_info():
    """Return road configuration."""
    with simulation_lock:
        by_direction = manager.get_vehicles_by_direction()
    
    return {
        "type": "fourway",
        "mode": "path_based_reservation",
        "road_length": manager.road_length,
        "num_vehicles": len(manager.vehicles),
        "target_vehicles": TARGET_VEHICLE_COUNT,
        "max_vehicles": MAX_VEHICLE_COUNT,
        "vehicles_by_direction": {
            direction: len(vehicles)
            for direction, vehicles in by_direction.items()
        },
        "intersection_center": {
            "x": intersection.center_x,
            "y": intersection.center_y
        }
    }


@app.get("/intersection/state")
def get_intersection_state():
    """Return intersection state."""
    with simulation_lock:
        state = intersection.get_state()
    
    return state


# ========================================
# TESTING & CONTROL ENDPOINTS
# ========================================

@app.post("/spawn/{direction}")
def spawn_vehicle_manual(direction: str, request: Optional[SpawnRequest] = None):
    """
    Manually spawn a vehicle from a specific direction.
    
    Args:
        direction: north, south, east, or west
        request: Optional destination specification
    
    Returns:
        Spawned vehicle information
    """
    # Validate direction
    direction = direction.lower()
    if direction not in Direction.all():
        raise HTTPException(status_code=400, detail=f"Invalid direction: {direction}")
    
    # Check vehicle limit
    with simulation_lock:
        if len(manager.vehicles) >= MAX_VEHICLE_COUNT:
            raise HTTPException(
                status_code=400, 
                detail=f"Maximum vehicle count reached ({MAX_VEHICLE_COUNT})"
            )
        
        # Get destination from request or random
        destination = None
        if request and request.destination:
            destination = request.destination.lower()
            if destination not in Direction.all():
                raise HTTPException(status_code=400, detail=f"Invalid destination: {destination}")
            if destination == direction:
                raise HTTPException(status_code=400, detail="Destination cannot be same as source")
        
        # Spawn vehicle
        vehicle = manager.spawn_vehicle(
            source=direction, destination=destination,
            vehicle_type=request.vehicle_type if request else "standard",
        )

        if not vehicle:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot spawn from {direction} — spawn point occupied, try again shortly"
            )
        
        return {
            "success": True,
            "vehicle": {
                "id": vehicle.vehicle_id,
                "source": vehicle.route.source,
                "vehicle_type": vehicle.vehicle_type,
                "destination": vehicle.route.destination,
                "turn_type": vehicle.route.turn_type,
                "position": vehicle.position,
                "speed": vehicle.speed
            },
            "total_vehicles": len(manager.vehicles)
        }


@app.post("/control/vehicle-count")
def update_vehicle_count(request: VehicleCountRequest):
    """
    Update target and maximum vehicle counts.
    
    Args:
        request: Vehicle count configuration
    
    Returns:
        Updated configuration
    """
    global TARGET_VEHICLE_COUNT, MAX_VEHICLE_COUNT
    
    # Validate
    if request.target_count < 0 or request.target_count > 30:
        raise HTTPException(status_code=400, detail="Target count must be between 0 and 30")
    
    if request.max_count is not None and (request.max_count < request.target_count or request.max_count > 30):
        raise HTTPException(status_code=400, detail="Max count must be >= target and <= 30")
    
    with simulation_lock:
        if request.max_count is None and request.target_count > MAX_VEHICLE_COUNT:
            raise HTTPException(status_code=400, detail="Target count exceeds the configured maximum")
        TARGET_VEHICLE_COUNT = request.target_count
        if request.max_count is not None:
            MAX_VEHICLE_COUNT = request.max_count
        
        return {
            "success": True,
            "target_count": TARGET_VEHICLE_COUNT,
            "max_count": MAX_VEHICLE_COUNT,
            "current_count": len(manager.vehicles)
        }


@app.post("/control/speed")
def update_simulation_speed(request: SimulationSpeedRequest):
    """
    Update simulation speed multiplier.
    
    Args:
        request: Speed configuration (1.0 = normal, 2.0 = 2x, 4.0 = 4x)
    
    Returns:
        Updated speed configuration
    """
    global simulation_speed
    
    # Validate
    if not math.isfinite(request.speed) or not 0.1 <= request.speed <= 16.0:
        raise HTTPException(status_code=400, detail="Speed must be between 0.1 and 16.0")
    
    with simulation_lock:
        simulation_speed = request.speed
    
    return {
        "success": True,
        "speed": simulation_speed,
        "description": f"{simulation_speed}x speed"
    }


@app.post("/control/pause")
def pause_simulation():
    """
    Pause the simulation.
    
    Returns:
        Pause status
    """
    global simulation_paused
    
    with simulation_lock:
        simulation_paused = True
    
    return {
        "success": True,
        "paused": simulation_paused,
        "message": "Simulation paused"
    }


@app.post("/control/resume")
def resume_simulation():
    """
    Resume the simulation.
    
    Returns:
        Resume status
    """
    global simulation_paused
    
    simulation_paused = False
    
    return {
        "success": True,
        "paused": simulation_paused,
        "message": "Simulation resumed"
    }


@app.post("/control/mode")
def update_control_mode(request: ControlModeRequest):
    """Update simulation control mode."""
    global intersection_ppo
    if request.mode not in ("assisted", "pure_v2v", "ppo"):
        raise HTTPException(status_code=400, detail="Invalid control mode")
    with simulation_lock:
        if request.mode == "ppo":
            policy = load_policy("intersection")
            if policy is None:
                raise HTTPException(status_code=503, detail="Intersection PPO checkpoint is unavailable.")
            manager.set_control_mode("pure_v2v")
            if intersection_ppo is None:
                intersection_ppo = LiveIntersectionPolicy(policy)
        else:
            intersection_ppo = None
            manager.set_control_mode(request.mode)
        return {
            "success": True,
            "mode": request.mode
        }


@app.post("/control/reset")
def reset_simulation():
    """Reset simulation: remove all vehicles and clear all state including collision metrics."""
    global intersection_ppo
    with simulation_lock:
        manager.reset()
        intersection_ppo = None

        return {
            "success": True,
            "message": "Simulation reset — all state cleared",
        }


@app.get("/safety/stats")
def get_safety_stats():
    """Return real-time collision and safety accuracy metrics."""
    with simulation_lock:
        return manager.get_safety_stats()


@app.get("/agents/state-counts")
def get_agent_state_counts():
    """Return counts of agents in each state (Phase 1)."""
    with simulation_lock:
        return manager.get_agent_state_counts()


@app.get("/control/status")
def get_control_status():
    """Return current simulation control state including accurate spawn counts."""
    with simulation_lock:
        return {
            "running":               simulation_running,
            "paused":                simulation_paused,
            "speed":                 simulation_speed,
            "target_vehicle_count":  TARGET_VEHICLE_COUNT,
            "max_vehicle_count":     MAX_VEHICLE_COUNT,
            "current_vehicle_count": len(manager.vehicles),
            "total_spawned":         manager.total_spawned,
        }


@app.get("/v2v/stats")
def get_v2v_stats():
    """Return aggregated V2V awareness metrics."""
    with simulation_lock:
        return manager.get_v2v_stats()
