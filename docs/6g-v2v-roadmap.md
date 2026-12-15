# Next milestone — 6G-oriented, network-aware V2V

## Starting point

Build on `v4.0.0`. Smart Intersection and Highway are the supported scenarios. Both use an in-memory message bus, and some coordination decisions read shared simulator state. Highway already checks received merge intent. Existing PPO policies make scenario-level decisions. The research question is whether agents can adapt their communication under delayed, missing, and stale packets while preserving traffic flow, emergency response, and safety.

## Implementation sequence

| Phase | Deliverable | Acceptance check |
| --- | --- | --- |
| 1. Preserve the baseline | Record seeded v4 results for Reservation Assisted, Pure V2V, and PPO. Trace which decisions use delivered messages and which use shared state. | Reproduce baseline results and identify the first intersection decision that should respond to missing or stale messages. |
| 2. Add wireless transport | Retain the current ideal bus and add a seeded per-receiver delivery queue on simulation time. Model latency, jitter, loss, finite capacity, expiry, and outages. | Ideal mode matches v4. Replays reproduce delivery traces. Tests cover reordering, expiry, and outages. |
| 3. Make coordination message-aware | Feed timestamped neighbor records into intersection negotiation. Use conservative fallback when critical information expires. | Impairments affect decisions through actual deliveries. Lost or stale packets cannot authorize unsafe movement. |
| 4. Integrate Sionna | Generate offline propagation profiles for clear and blocked links in a small intersection. Use PHY or SYS for documented packet-error modeling if needed. | Profiles are replayable and record scene geometry, radio assumptions, versions, and seeds. |
| 5. Train adaptive agents | Compare a fixed broadcast policy, rule-based adaptation, and a shared learned policy that each vehicle runs on local state and received messages. Start with status and intent transmission timing. | On fresh seeds, evaluate whether adaptive messaging reduces overhead at comparable waiting, throughput, and emergency response. |
| 6. Extend to Highway and the dashboard | Apply the transport to merge intents, gap offers, yields, and grants. Expose delivery, delay, drop, and expiry events. | Both scenarios have reproducible comparisons, and dashboard events match the transport trace. |

## Safety and evaluation

Physical clearance, collision checks, committed maneuvers, and emergency priority stay in the deterministic safety layer. Preserve separate boundaries for transport, radio profiles, and vehicle coordination. Compare ideal v4, impaired fixed messaging, impaired rule-based adaptation, and impaired learned adaptation with paired demand seeds. Repeat under Sionna-informed profiles. Track delivery ratio, message age, overhead, p95 wait, throughput, emergency response, and unsafe requests rejected by the safety layer.

## NVIDIA integration

Run Sionna in a separate research environment. Start with an offline Sionna RT compatibility trial because GPU availability has not been verified. Keep packet scheduling and end-to-end delay in the framework. Use the NVIDIA 6G Developer Program resources to assess Aerial Omniverse Digital Twin for larger scenes and CUDA-accelerated RAN for later testbed work. Dynamic Route Selection and OpenStreetMap remain future scope. Frame the milestone as 6G-oriented research.

- [NVIDIA Sionna documentation](https://nvlabs.github.io/sionna/)
- [NVIDIA 6G Developer Program](https://developer.nvidia.com/6g-program)
- [NVIDIA AI Aerial documentation](https://docs.nvidia.com/aerial/index.html)

## First implementation task

Capture v4 baseline runs and audit Smart Intersection message consumers. Use that audit to define the transport interface and choose one admission decision to validate with fresh, delayed, and missing messages before integrating Sionna.
