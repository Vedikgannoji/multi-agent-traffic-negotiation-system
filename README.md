# Multi-Agent V2V Traffic Negotiation Framework

## What it is

A vehicle-to-vehicle (V2V) coordination framework for autonomous vehicle agents. Agents exchange status, intent, and priority messages to coordinate intersection crossings, highway merges, overtakes, and emergency passage. Rule-based and learned controllers act on the same traffic demand, and deterministic clearance checks govern movement.

## The coordination problem

At intersections and highway merges, vehicles need to decide who proceeds, who yields, and when there is room to move. A ramp vehicle that waits for an uncoordinated gap can hold up the queue behind it. Vehicles on compatible intersection approaches can lose time if they take turns unnecessarily. Emergency vehicles add urgency while conflicting traffic still needs time to clear.

## How the framework helps

- **Reduce avoidable waiting and keep traffic moving.** Compatible approaches can cross together. A mainline vehicle can slow to create a merge gap, and the ramp vehicle rechecks clearance before entering.
- **Make better-informed autonomous decisions.** Agents exchange observations and intentions so coordination can account for nearby traffic, planned maneuvers, and emergency priority. PPO can adjust admission or merge timing within the same safety constraints.
- **Measure the trade-offs.** Seeded comparisons track waiting time, throughput, collisions, and emergency response. Smart Intersection PPO reduced mean scenario p95 wait in one held-out evaluation and matched Pure V2V in a fresh replication. Highway PPO matched standard V2V on the key merge metrics reported below.

**Python · FastAPI · React · NumPy PPO**

## Architecture

| Layer | Responsibility | Implementation |
| --- | --- | --- |
| Vehicle agents | Maintain motion, route intent, neighbor awareness, and negotiation state | [Vehicle agents](simulation/vehicle.py) |
| V2V messaging | Carry status and intent, priority, yield, proceed, and grant messages | [In-memory message bus](simulation/communication.py) |
| Coordination | Rank intersection requests, negotiate highway gaps, and handle emergency priority | [Intersection negotiation](simulation/negotiation.py) · [Highway coordination](simulation/highway.py) |
| Safety and motion | Enforce path conflicts, physical clearance, following distance, and lane occupancy | [Intersection arbiter](simulation/fourway_intersection.py) · [Traffic manager](simulation/fourway_traffic_manager.py) · [Highway coordination](simulation/highway.py) |
| Learned policies | Apply action masks and run PPO controllers for crossing admission or merge timing | [Intersection environment](simulation/rl_intersection.py) · [Highway environment](simulation/rl_highway.py) · [PPO trainer](simulation/rl_ppo.py) |
| Observability | Expose vehicle state, active links, maneuver events, and seeded comparisons | [FastAPI backend](backend/main.py) · [React dashboard](frontend/) |

A Smart Intersection agent broadcasts its position, speed, and intent. Nearby receivers update their awareness, and the shared negotiation engine ranks approaching lane leaders by waiting time, distance, and queue position. Compatible approaches can cross together. A conflicting approach waits until the protected space clears. The dashboard shows delivered messages as directional arrows, with colors for negotiating, yielding, proceeding, and other advertised states.

Highway agents request a maneuver and exchange messages with nearby vehicles. A mainline follower can slow to open a gap for a ramp vehicle. Front and rear clearance are checked again before the vehicle moves, and both lanes remain occupied during the transition.

The current framework uses an in-memory communication model and simulated vehicle dynamics. Smart Intersection's **Pure V2V** mode uses a shared negotiation engine. PPO policies make scenario-level decisions within the same deterministic safety checks.

## Coordination modes

| Scenario | Modes | What they control |
| --- | --- | --- |
| Smart Intersection | **Reservation Assisted**, **Pure V2V**, **Learned V2V (PPO)** | Reservation Assisted uses corridor phases and grants with messaging disabled. Pure V2V negotiates crossing access. PPO requests admission for one or two compatible lane leaders every 0.5 simulated seconds. |
| Highway | **V2V off**, **Cooperative V2V**, **Learned merge timing (PPO)** | All modes use front and rear gap checks. Cooperative V2V helps open gaps for the ramp. Optional PPO adjusts the timing of an ordinary ramp gap offer within bounded conditions. |

Smart Intersection models one straight-through lane per approach. Declared destinations and turn types are used as intent metadata. Highway models two through lanes and a curved on-ramp, with separate checks for passing and returning to the right lane.

Ambulances, fire trucks, and police vehicles can be dispatched in either scenario. At the intersection, already committed conflicts clear before the emergency approach is served. On Highway, nearby agents can yield out of the response corridor, and ramp priority respects queue order. Emergency decisions stay within the rule-based coordination layer.

## Run the framework

Use Python 3.12 for the backend. From the repository root:

```sh
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

In a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

Open the [dashboard](http://localhost:5173). The API runs on [port 8000](http://localhost:8000). Select a scenario and controller, then use **Controller comparison** to replay 120 simulated seconds of seeded demand. Both learned modes are opt-in, and the dashboard loads the bundled checkpoints from `simulation/policies/`.

## Training and reproducible evaluation

Run the rule-based Smart Intersection benchmark and compare the bundled PPO checkpoint against it:

```sh
python -m simulation.rl_benchmark --traffic balanced directional dense emergency --seeds 42 2026 --seconds 120
python -m simulation.rl_benchmark --model simulation/policies/intersection.npz --traffic balanced directional dense emergency --seeds 42 2026 --seconds 120
python -m simulation.rl_highway --model simulation/policies/highway.npz --seeds 91 317 1109 5153 7013
```

To train new checkpoints:

```sh
python -m simulation.rl_ppo --steps 12000 --seed 7
python -m simulation.rl_ppo --steps 8192 --seed 11 --strategy serve --initial-model artifacts/rl/intersection_ppo.npz --output artifacts/rl/intersection_ppo_serve.npz
python -m simulation.rl_ppo --scenario highway --steps 12288 --seed 37
```

Training draws demand seeds from 10000–999999. Use seeds outside that range for evaluation and reserve fresh seeds for the final comparison. The trainer writes candidate checkpoints under `artifacts/rl/`. The intersection benchmark records an arrival-schedule hash and includes time spent in upstream queues and accrued wait on unfinished trips. Highway reports merges, exits, hard braking, ramp waiting, and emergency completions and response times.

### v4.0.0 benchmark results

| Scenario | Result against rule-based V2V |
| --- | --- |
| Smart Intersection | Mean scenario p95 wait fell from **56.76 s to 51.54 s** across 12 held-out cases. Across 16 fresh replication cases, PPO matched Pure V2V at **53.12 s**. |
| Highway | Across 20 held-out cases, PPO matched standard V2V on **377 merges**, **12 hard-braking events**, **10 emergency exits**, and **1,109.35 vehicle-seconds** of ramp waiting. |

Both learned controllers recorded zero collisions in these evaluations. Highway PPO remains available for experiments alongside standard V2V.

## Verification

```sh
python -m pytest -q
python test_handover_safety.py
python run_stress_testing.py
```

Run `npm run lint` and `npm run build` from `frontend`. The [seeded stress-test report](stress_test_results.md) covers Reservation Assisted and Pure V2V under different traffic densities and simulation speeds.
