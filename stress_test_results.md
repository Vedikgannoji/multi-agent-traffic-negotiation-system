# Smart Intersection Verification

`python run_stress_testing.py` runs four seeded cases per control mode. Each case targets at least 150 completed crossings. Speeds are simulation multipliers.

| Mode | Density | Speed | Seed | Safe | Failed | Collision events |
|---|---:|---:|---:|---:|---:|---:|
| Reservation Assisted | 8 | 2x | 2026 | 150 | 0 | 0 |
| Reservation Assisted | 8 | 2x | 42 | 150 | 0 | 0 |
| Reservation Assisted | 12 | 4x | 42 | 150 | 0 | 0 |
| Reservation Assisted | 20 | 16x | 17 | 151 | 0 | 0 |
| Pure V2V | 8 | 2x | 2026 | 150 | 0 | 0 |
| Pure V2V | 8 | 2x | 42 | 150 | 0 | 0 |
| Pure V2V | 12 | 4x | 42 | 150 | 0 | 0 |
| Pure V2V | 20 | 16x | 17 | 150 | 0 | 0 |

**Total:** 1,201 safe crossings and zero collision events across the eight cases. Before the admission fix, seeds 2026 and 42 at eight vehicles and 2x in Pure V2V produced four and five collision events respectively.

The separate 20-vehicle Reservation Assisted handover test produced 120 safe crossings, zero collision events, 17 corridor switches, and parallel crossings in both corridors. Its longest gap between crossings was 17.3 simulated seconds.

## Historical Pure V2V stress report

These earlier runs used an unseeded harness and the previous negotiation counters.

| Density | Speed | Total Crossings | Safe Crossings | Collisions | Negotiations | Yield Decisions |
|---------|-------|-----------------|----------------|------------|--------------|-----------------|
| 5 | 1.0x | 300 | 300 | 4 | 14890 | 263 |
| 5 | 2.0x | 300 | 300 | 12 | 7926 | 254 |
| 10 | 2.0x | 300 | 300 | 1 | 51169 | 416 |
| 10 | 4.0x | 300 | 300 | 2 | 27424 | 439 |
| 15 | 4.0x | 300 | 300 | 0 | 36344 | 463 |
| 15 | 8.0x | 300 | 300 | 0 | 19203 | 498 |
| 20 | 8.0x | 300 | 300 | 1 | 21055 | 503 |
