# Multi-Agent Traffic Negotiation Simulator

<p align="center">
  Multi-agent traffic simulation platform for autonomous vehicle coordination, communication, and negotiation.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-Backend-blue" />
  <img src="https://img.shields.io/badge/FastAPI-API-green" />
  <img src="https://img.shields.io/badge/React-Frontend-61DAFB" />
  <img src="https://img.shields.io/badge/Multi--Agent-Systems-orange" />
</p>

---

## Overview

Urban traffic congestion continues to impact mobility, fuel efficiency, economic productivity, and environmental sustainability. Traditional traffic management systems often rely on centralized control mechanisms and fixed policies that struggle to adapt to rapidly changing traffic conditions.

This project explores a decentralized alternative where autonomous vehicles operate as intelligent agents capable of perceiving their environment, communicating with nearby agents, negotiating decisions, and learning cooperative behaviors.

The simulator serves as a platform for studying how autonomous vehicles can coordinate safely and efficiently while balancing individual objectives with collective traffic goals.

---

## Key Capabilities

### Autonomous Vehicle Agents

Each vehicle is modeled as an independent agent with:

* Position awareness
* Speed and motion control
* Direction and destination tracking
* Waiting time monitoring
* Priority handling
* State-based behavior

### Agent Communication

Agents exchange information about:

* Position
* Speed
* Direction
* Intent
* Local traffic conditions

Enabling cooperative and decentralized decision-making.

### Negotiation Framework

Vehicles can coordinate actions through negotiation mechanisms that support:

* Conflict resolution
* Priority determination
* Cooperative yielding
* Resource sharing
* Safe traffic movement

## Intersection control

- **Reservation Assisted** uses intersection rules for corridor phases, crossing grants, and a drain-and-clear handover. Opposing traffic can cross in parallel along compatible lanes. V2V messaging is disabled in this mode.
- **Pure V2V** uses the shared simulator negotiation engine to rank lane leaders by waiting time, distance, and queue position. A conflicting movement waits for physical clearance. Agents broadcast intent, ETA, priority, and crossing decisions over an in-memory message bus.
- **Emergency priority** supports ambulances, fire trucks, and police vehicles in both modes. Priority activates when the emergency vehicle or the head of its queue nears the stop line. Already committed conflicts clear first, then the emergency approach is served. Priority ends once the rear of the emergency vehicle clears the intersection with a three-metre buffer. Dispatch an emergency vehicle using the **Vehicle type** selector and a direction button.

The intersection uses a single straight-through lane per direction. Admission checks conflicts between the simulated paths, so opposing lanes can cross together and perpendicular lanes wait for clearance. Declared destinations and turn types are intent metadata.

In Pure V2V, dashed arrows point from sender to receiver for messages the receiver actually accepted. The map retains the latest delivery per direction and message type for 0.8 simulated seconds. Routine status is blue, negotiating is amber, yielding is violet, and proceeding or crossing is green. Status packets use the state or decision advertised by the sender.

### Headless reinforcement learning

`simulation.rl_intersection.IntersectionEnv` runs Smart Intersection with a fixed 20 Hz physics clock and a decision every 0.5 simulated seconds. The policy can request a reservation for one lane leader, request two compatible leaders, or wait. `action_masks()` exposes valid requests, and the simulator rechecks each request at grant time. Emergency priority serves the emergency approach independently of the policy while conflicting committed traffic clears.

Replay both rule-based controllers with the same seeded traffic and time limit:

```sh
python -m simulation.rl_benchmark --traffic balanced directional dense emergency --seeds 42 2026 --seconds 120
```

The benchmark emits JSON with an arrival schedule hash per case. Each approach retains vehicles in an upstream queue until its spawn point opens. Throughput counts cleared crossings per simulated minute. Wait includes time in the upstream queue and time moving below 0.5 m/s before the stop line, including wait accrued by unfinished trips. The report gives overall and per-approach wait percentiles, safety counts, emergency arrivals and entries, and response times from scheduled dispatch to first entry for emergencies that reached the junction.

The environment exposes `reset(seed=...)`, `step(action)` and `action_masks()` without additional dependencies. Observations are 48 normalized values across four approaches, covering queue depth, stopped vehicles, longest accrued wait, leader motion and turn, and whether the approach has protected occupancy, a reservation, or emergency priority. Reward increases for safe crossings and decreases with waiting, with extra cost for emergency wait, accumulated wait beyond 30 seconds, and collisions.

#### Train and evaluate masked PPO

```sh
python -m pip install -r requirements-rl.txt
python -m simulation.rl_ppo --steps 12000 --seed 7
python -m simulation.rl_benchmark --model artifacts/rl/intersection_ppo.npz --traffic balanced directional dense emergency --seeds 42 2026 --seconds 120
```

The NumPy trainer cycles through all four profiles and draws demand seeds from 10000–999999. Model evaluation uses deterministic masked actions and accepts evaluation seeds outside that range. The benchmark replays the same arrival schedule for each controller. Compare collisions and failed crossings first, then throughput, mean and p95 wait, per-approach p95 wait, and emergency entry counts and response times. Checkpoints are local training artifacts under `artifacts/rl/` by default.

The learned controller's benchmark also reports waits when an admission was available, pair opportunities, and requests by approach. To test a work-conserving policy, pass `--strategy serve`. This keeps every simulator-approved admission action and allows waiting when no admission is available. `--strategy pair` also gives precedence to a compatible pair when one is available. Both strategies start from the simulator's safety mask. Pass `--initial-model` to warm-start from saved weights and use a new `--output` path for each candidate. Select candidates on validation seeds and reserve fresh seeds for the final comparison.

### Learned modes in the dashboard

- In Smart Intersection, select **Learned V2V (PPO)** under **Coordination**. The model requests lane-leader admissions every 0.5 simulated seconds. The same reservation, conflict, and emergency rules that protect Pure V2V recheck each request.
- In Highway, enable **Cooperative V2V** and **Learned merge timing (PPO)** before starting a new run. PPO can adjust the timing of a gap offer for an ordinary ramp vehicle within bounded conditions. Emergency handling, gap clearance, grant revocation, and protection of active merges remain with the simulator.
- Each scenario's **Controller comparison** replays 120 simulated seconds of seeded demand in isolated runs. Learned modes are opt-in. The API reads the bundled checkpoints from `simulation/policies/`, while training writes candidate checkpoints to `artifacts/rl/`.

Train and evaluate a Highway checkpoint locally:

```sh
python -m simulation.rl_ppo --scenario highway --steps 12288 --seed 37
python -m simulation.rl_highway --model artifacts/rl/highway_ppo.npz --seeds 91 317 1109 5153 7013
```

The bundled intersection checkpoint warm-starts from the 12,000-step seed-7 run and adds 8,192 `serve` steps with seed 11. It improved mean scenario p95 wait from 56.76 to 51.54 seconds over 12 held-out cases and matched Pure V2V at 53.12 seconds in 16 replication cases. Highway's bundled checkpoint uses 12,288 steps with seed 37. Across 20 held-out cases it matched standard V2V's 377 merges, 12 hard brakes, 10 emergency exits, and 1,109.35 ramp vehicle-seconds. The learned Highway mode is available for experiments. Rule-based controllers remain the default.

---

## Agent Lifecycle

```text
APPROACHING
      ↓
NEGOTIATING
      ↓
WAITING
      ↓
CROSSING
      ↓
EXITED
```

Each agent continuously evaluates its environment and updates its behavior according to surrounding traffic conditions.

---

## Features

### Simulation Engine

* Real-time traffic simulation
* Dynamic vehicle generation
* Agent lifecycle management
* Safety monitoring
* Collision detection
* Configurable traffic density

### Multi-Agent Framework

* Autonomous vehicle agents
* State-driven behavior model
* Decentralized coordination
* Negotiation support
* Extensible communication architecture

### Analytics & Monitoring

* Traffic flow statistics
* Safety metrics
* Agent state monitoring
* Throughput analysis
* Real-time dashboard

### Interactive Dashboard

* Live simulation visualization
* Agent monitoring
* Traffic analytics
* Safety analytics
* Simulation controls

---

## Technology Stack

| Layer      | Technology                       |
| ---------- | -------------------------------- |
| Backend    | Python, FastAPI                  |
| Frontend   | React, Vite                      |
| Simulation | Custom Traffic Engine            |
| Agents     | Autonomous Agent Model           |

---

## Installation

### Clone Repository

```bash
git clone <repository-url>
cd <repository-name>
```

### Backend Setup

Use Python 3.12 with the pinned dependencies.

```bash
python -m pip install -r requirements.txt
```

Start backend:

```bash
python -m uvicorn backend.main:app --reload
```

Backend URL:

```text
http://localhost:8000
```

### Frontend Setup

```bash
cd frontend
npm ci
npm run dev
```

Frontend URL:

```text
http://localhost:5173
```

---

## Running the Simulator

1. Start the backend server.
2. Start the frontend application.
3. Open the dashboard in your browser.
4. Configure traffic density.
5. Observe agent behavior and system metrics in real time.

---

## Metrics

| Metric | Definition |
|---|---|
| Collision events | New overlapping vehicle pairs detected by the simulator. |
| Safe and failed crossings | One outcome per vehicle. A collision can fail both vehicles before clearance. Passing accuracy is safe crossings divided by recorded outcomes. |
| Throughput | Completed crossings at the intersection or exits on the highway, reported as vehicles per simulated minute. The dashboard uses count differences over roughly five simulated seconds. |
| Queued vehicles | Vehicles in each of the four intersection approach queues at the current tick. |
| V2V traffic | Sent broadcasts, in-range receptions, and an estimated message rate per simulated second. |
| Negotiation success | The selected vehicle reached the intersection. Cancelled sessions count as unsuccessful and active sessions are excluded from the success rate. |
| Emergency response time | Simulated time from dispatch to junction entry at the intersection, or to exit on the highway. The dashboard reports the mean for completed responses. |

## Verify

```bash
python -m pytest -q
python test_handover_safety.py
python run_stress_testing.py
```

Run `npm run lint` and `npm run build` from `frontend`. See [stress-test results](stress_test_results.md) for the seeded verification matrix.

---

## Research Applications

This platform can be used to study:

* Multi-Agent Systems
* Autonomous Vehicles
* Vehicle-to-Vehicle Communication
* Cooperative Decision Making
* Distributed Coordination
* Intelligent Transportation Systems
* Traffic Optimization

---

## Highway Coordination

Choose **Highway** from the dashboard's scenario selector. The highway has two through lanes and one ramp. Select the traffic level, seed, and V2V mode, then start a new run. Switching scenarios preserves each run and advances only the selected one.

- Ramp vehicles announce merge intent and ETA as they approach the wait line. The lead vehicle can roll slowly into the separated portion of the curve while waiting for a safe gap. With V2V enabled, the mainline follower can slow to open a gap and preserve it until the ramp vehicle finishes merging. Vehicles recheck front and rear clearance before entering the mainline and reserve both lanes through the maneuver.
- Vehicles steer gradually for lane changes. A pass requires fewer vehicles ahead in the passing lane, a sustained speed advantage, and enough road to complete it. The passing vehicle tracks the slower car and returns after clearing it when there is enough room and the right lane can sustain a similar speed. Waiting ramp requests take priority over new passing requests.
- Choose **Ambulance**, **Fire truck**, or **Police** in the vehicle selector and dispatch from either lane or the ramp. On the mainline, a responder requests the left lane. With V2V enabled, nearby left-lane traffic yields right when it has a safe gap and ordinary traffic defers new moves into the response corridor. On the ramp, priority goes to the head of the responder's queue so vehicles merge in lane order. Committed maneuvers finish and all vehicles still use the same front and rear gap checks.
- The dashboard shows completed emergency responses and mean dispatch-to-exit time when an emergency vehicle has been dispatched.
- **Run comparison** replays the same arrival schedule and vehicle speeds for 120 simulated seconds with V2V on and off. Both modes use the same base clearance checks and car-following model. The comparison reports completed merges alongside admitted ramp vehicles to show how many merged within the observation window.
- Mean merge delay covers completed merges, from the first merge request to the end of the lane change. Run-average throughput divides exits by elapsed simulated time. A hard-braking event begins when actual deceleration reaches 4.5 m/s².

The movement model uses fixed steps and conservative lane occupancy for collision checks. Highway tests cover expiring requests, competing claims, gaps closing after a grant, occupied return lanes, and seeded dense traffic in both modes.

## Roadmap

1. **Reinforcement learning** — train and evaluate intersection and highway policies against the existing controller baselines using held-out seeds.
2. **Project optimization and deployment** — verify the simulator and dashboard and package them for deployment.

OpenStreetMap is a future source of road geometry after deployment.

## License

This project is intended for educational, research, and experimentation purposes.
