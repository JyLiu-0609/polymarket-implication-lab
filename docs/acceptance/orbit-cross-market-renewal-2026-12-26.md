# Orbit · Long cross-market observation with rule renewal

The original shadow runner admitted the cohort once and capped the comparison at four minutes. The longer protocol supports 30–60 minute trials with the existing 300-second metadata gate. It pins the exact runner source and effective configuration, requires a preregistration timestamp, and renews the two markets and both order-book constraints at declared slot boundaries. The pricing gates and one-check-per-arm budget are preserved.

Renewal slots stay in the full denominator and reserve both arms for fresh evidence. Late or failed renewals suspend pricing for the affected pairs until an on-time recheck. A changed frozen rule, new clarification, or incompatible order constraint retires the pair. The runner halts on STOP, a paused source, clock discontinuity or a terminal stream failure. The study database stays separate from the original collector. The offline checks replay each priced decision against its exact accepted rule generation, constraint receipts and raw depth frame.

## Verification

| Evidence | Observed result |
| --- | --- |
| Old runner, focused regressions | Rejected the 30-minute schedule and lacked the explicit late/failure and change isolation checks |
| Full isolated virtual trial with fixture books and a metadata timeout | 60 planned and recorded slots, 9 scheduled renewal gaps, 5 additional blocked slots, 46 checks per arm, 9 simulated constraint reads and zero actual HTTP requests |
| Renewed evidence audit | Recomputed decisions across multiple constraints, rejected a changed config, a late activation and a row citing the wrong generation |
| Historical S1 real public depth replay | Recomputed 28 of 48 planned pair intervals and matched 18 distinct snapshots to the tape. The original clock interruption and 20 missing intervals were preserved. |
| Archived S3 real REST constraint replay | All 30 retained batches arrived before their recorded checks; the 60 same-market constraint comparisons kept the original identities and terms |
| Local suite | 468 tests passed |

The 30-minute renewal verification is a synthetic fault-injection test. The S1 replay and S3 constraint comparison use retained real public data. The latter checks version compatibility on the two existing single-market controls. A live 30-minute cross-market comparison still requires a cohort with independent rule approval. The existing six prepared review directions remain pending.

```sh
python -m unittest discover -s tests -p test_orbit_shadow.py -v

# Replay the archived S1 observation from its pinned historical source.
orbit_s1_source="$(mktemp)"
git show b5470b7:scripts/observe_orbit_shadow.py > "$orbit_s1_source"
python scripts/check_orbit_shadow.py local/orbit-live-workbench/S1-shadow \
  --runner-source "$orbit_s1_source" --allow-partial --depth-attribution
```

For the next approved live cohort, register new market IDs, exact rule pins, independent rule-review references, the runner source digest and the effective configuration digest before acquisition. A representative design is 1,800 seconds in 30-second slots, renewing every 6 slots. Start in a new isolated directory and check the host window and original STOP control first. Keep renewal gaps, explicit failures and interruptions in the denominator. Compare against the scheduled checks on the same feed before drawing a conclusion about cross-market priceability.

The normal runner uses the default Orbit configuration with REST constraints, a 32 MiB tape ceiling, a bounded request timeout and zero renewal retries. To compute the same candidate configuration digest before registering, load `load_config()`, set `book_transport` to `rest` and `forward_tape_limit_bytes` to `32*1024*1024`, then compute `digest(renewal_config(cfg))` using the functions from the runner and `polyarb.util`. Record the planned refresh slots and preserve the actual receipt. No blank or approved cohort was created by this validation.
