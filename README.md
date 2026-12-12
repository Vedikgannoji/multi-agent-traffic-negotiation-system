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

- **Reservation Assisted** uses corridor phases, crossing grants, and a drain-and-clear handover. Opposing traffic can cross in parallel along compatible lanes.
- **Pure V2V** uses the shared simulator negotiation engine to rank lane leaders by waiting time, distance, and queue position. A conflicting movement waits for physical clearance. Agents broadcast intent, ETA, priority, and crossing decisions over an in-memory message bus.
- **Emergency priority** supports ambulances, fire trucks, and police vehicles in both modes. Priority activates when the emergency vehicle or the head of its queue nears the stop line. Already committed conflicts clear first, then the emergency approach is served. Priority ends once the rear of the emergency vehicle clears the intersection with a three-metre buffer. Dispatch an emergency vehicle using the **Vehicle type** selector and a direction button.

The intersection uses a single lane per direction with axis-aligned motion. Destination and turn type are route metadata used by the conflict matrix. The live map visualizes those lanes, the actual stop positions, and V2V conflicts.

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
