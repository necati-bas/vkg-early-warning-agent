# Example output: daily report

Unedited output of `python -m agent report --json report.json` on the synthetic dataset (model `claude-opus-5-5`, effort `high`). The agent had not seen the ground-truth file; it found the three injected anomalies through its own SPARQL queries.

## Query trace

Every tool call the agent made, in order, with the purpose it stated (the `--json` file also stores each full query).

| # | Tool | Purpose |
|---|---|---|
| 1 | `describe_schema` |  |
| 2 | `run_sparql` | Production date range and vehicle count |
| 3 | `run_sparql` | Test date range |
| 4 | `run_sparql` | Feedback date range |
| 5 | `run_sparql` | Batch delivery date range |
| 6 | `run_sparql` | Vehicles and batches per part type |
| 7 | `run_sparql` | Complaints by category overall |
| 8 | `run_sparql` | Complaint rate per batch, top 25 |
| 9 | `run_sparql` | Category breakdown of complaints for 2026-03-02 batches |
| 10 | `run_sparql` | Baseline category counts for other batches per part type |
| 11 | `run_sparql` | Batch x category combos with >=3 complaints |
| 12 | `run_sparql` | Time window of water ingress complaints for suspect seal batch |
| 13 | `run_sparql` | Baseline complaint and water ingress rate for all other SEAL batches |
| 14 | `run_sparql` | Failure rate per station and test type |
| 15 | `run_sparql` | Fail dates and values at PLANT-S-L3-EOL brake calibration |
| 16 | `run_sparql` | Monthly volume, fails and mean value at PLANT-S-L3-EOL brake calibration |
| 17 | `run_sparql` | Weekly trend of brake calibration at PLANT-S-L3-EOL from May |
| 18 | `run_sparql` | Check whether brake calibration fails are tied to a brake-sensor batch or the station |
| 19 | `run_sparql` | Monthly incoming inspection defects and rejections per supplier |
| 20 | `run_sparql` | Per-batch inspection results for SUP-04 and SUP-02 since April |
| 21 | `run_sparql` | Incoming inspection of the suspect seal batch |
| 22 | `submit_report` |  |

15 model requests, 22 tool calls. Tokens: 163,488 cache read, 19,571 cache write, 32 uncached input, 9,630 output.

## Report

Review covered all data: production and EOL tests from 2026-01-05 to 2026-06-30 (3,175 vehicles, 9,525 tests), batch deliveries from 2025-12-29 to 2026-06-29 (162 batches), and 120 complaints dated 2026-02-21 to 2026-09-28. Three signals clearly stand out. (1) Seal batch B-SUP02-20260302 has a water-ingress complaint cluster: 21 of 57 vehicles (36.8%) versus 7 in 3,118 vehicles (0.22%) for all other seal batches. (2) Station PLANT-S-L3-EOL had a brake-sensor-calibration failure spike from 2026-05-29 to 2026-06-11, caused by the station and not by a batch. (3) Supplier SUP-04 (brake sensors) shows rising incoming-inspection defects, ending in 3 rejected batches in a row in late June.

## 1. [HIGH] Water-ingress complaint cluster on SEAL batch B-SUP02-20260302 (SUP-02)
- Signal: batch_complaint_cluster | Entity: `B-SUP02-20260302`
- Evidence: 21 complaints from 57 vehicles (36.8%), all in category water_ingress; average severity 2.57 of 3. Vehicles were produced 2026-03-03 to 2026-03-09, and complaints arrived 2026-04-10 to 2026-06-29. Baseline for all other SEAL batches: 99 complaints in 3,118 vehicles (3.2%), of which only 7 are water_ingress (0.22%), so this batch's rate is about 165x higher. This batch accounts for 21 of the 28 water_ingress complaints in the whole fleet. The other seal batch from the same week (B-SUP01-20260302, 68 vehicles) has 0 water_ingress complaints. The CONTROL_UNIT, WIRING_HARNESS and BRAKE_SENSOR batches of week 2026-03-02 also look elevated, but only because they were built into the same vehicles. Incoming inspection did not catch the problem (1 defect in 80 samples, ACCEPTED), and the EOL WATER_TIGHTNESS test recorded 0 failures at all stations.
- Recommended action: Open an 8D with SUP-02 on seal batch B-SUP02-20260302. Contain the remaining stock and check field vehicles from this batch (proactive inspection or recall assessment). Review why incoming inspection and the EOL water-tightness test did not detect the defect.

## 2. [HIGH] Brake sensor calibration failure spike at PLANT-S-L3-EOL (late May to mid June 2026)
- Signal: test_station_anomaly | Entity: `PLANT-S-L3-EOL`
- Evidence: Overall: 16 FAIL in 667 BRAKE_SENSOR_CALIBRATION tests (2.4%). The other 4 stations had 1 FAIL in 2,508 tests (0.04%). All 16 failures fall between 2026-05-29 and 2026-06-11, and every failing value is at or above the upper limit of 5.25 mm (5.250 to 5.395 mm). Weekly results: wk of 05-25: 2/30; wk of 06-01: 5/26; wk of 06-08: 9/21 (43%); 0 failures before or after. The weekly mean value drifted from about 4.98-4.99 mm (early May) to 5.02 (wk 05-18), 5.11 and then 5.19 mm, and dropped back to 4.99 mm from the week of 06-15. The same brake-sensor batches (B-SUP03/B-SUP04 of 20260525, 20260601 and 20260608) had 0 failures at all other stations, which points to the station itself (drift or calibration of equipment or fixture).
- Recommended action: Find the root cause of the measurement drift at PLANT-S-L3-EOL (gauge calibration and fixture logs, changes around 2026-05-20 to 05-29) and confirm that the fix around 2026-06-12 holds. Re-check vehicles tested at this station from 2026-05-18 to 2026-06-14, including near-limit passes. Add drift monitoring on the station's mean value.

## 3. [HIGH] Rising incoming-inspection defects and 3 rejected batches at SUP-04 (BRAKE_SENSOR)
- Signal: incoming_inspection_trend | Entity: `SUP-04`
- Evidence: Monthly defects per inspection samples: Jan 2/320, Feb 5/320, Mar 6/400, Apr 2/320 (0.6%), May 8/320 (2.5%), Jun 25/400 (6.25%). Per batch: 0-1 defects per 80 in April, then 3/80 for weeks 05-25, 06-01 and 06-08, then 8/80, 6/80 and 5/80 for B-SUP04-20260615, B-SUP04-20260622 and B-SUP04-20260629, all REJECTED. These are the only rejected batches in the data. The other suppliers stayed at 1-4 defects per month in June (only SUP-02 reached 10/400, with no rejections).
- Recommended action: Escalate to SUP-04: request a root-cause analysis and corrective action. Tighten incoming inspection on SUP-04 deliveries until 3 batches in a row are clean. Secure brake-sensor supply through SUP-03 if needed. Monitor field and EOL data for the accepted SUP-04 batches with 3 defects each (B-SUP04-20260525, B-SUP04-20260601, B-SUP04-20260608).
