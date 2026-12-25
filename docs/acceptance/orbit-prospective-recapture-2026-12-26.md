# Orbit · Measured recapture in the next forward trial · 2026-12-26 Taipei

The historical latency replay suggested repricing from the latest already-received depth. The prospective runner now accepts an explicit `trigger_capture: "latest_after_gate"` registration. The plan still pins the runner file, effective configuration, each market rule and an independent approval. This mode also pins the shared pricing implementation via `polyarb.ledger.code_version()`.

## Observable trial behavior

The scheduled arm continues to price the last available pre-endpoint capture on the preregistered clock. The event arm records a valid synchronized cue, checks stop and stream state, then takes a second local snapshot of the already-running stream. It records the cue and repricing book references, local capture and pricing/evidence time, and any replaced legs. Pricing uses the actual decision start clock for the event arm. This makes time spent checking state and recording cue evidence count toward the original quote freshness gate. A change of subscription or a book older than the cue blocks the event arm. If no event pricing check started before the endpoint, the event arm can use the endpoint result. Once a check has started, even a failed check consumes the arm's slot. A backward clock observation ends the run as a partial window.

The verifier ties both sets of saved references to the original tape, checks the signal and decision clocks and the bound pricing implementation, and recomputes quotes and the timing summary. It verifies the records the runner actually used. It cannot establish that every upstream message arrived or measure exchange-to-host time separately from the observed receipt clock. No new HTTP requests are needed for the local recapture.

## Evidence observed this round

| Source | Result |
| --- | --- |
| Normal CLI on an actual public candidate with no curated approval | Exit 2 with `independent_rule_approval_missing`; the trial directory was never created. |
| Closed real S1 archive, original source and partial-window flag | Recomputed 28 of 48 planned observations and matched 18 distinct book records to tape. Preserved 20 unobserved observations and the original clock interruption. |
| Virtual 30-minute scenario with fixture approvals and injected renewal failure | Retained 60 of 60 planned slots, including nine renewal gaps and five subsequent slots refused after one failed renewal. Both arms performed 46 checks. All 92 decisions with books recomputed from the saved evidence. |
| First event in the virtual scenario | The two selected snapshots differed from the cue and the clock recorded a deliberately injected 20 ms re-capture. The auditor rejects modified latency, mismatched source references and changed pricing code. |

The 20 ms number is an injected virtual-clock input. It is not a production latency measurement. The targeted regression also checks that a stale book is assessed at computation start and that a changed stream connection cannot price the overlap. The [machine-readable evidence](orbit-prospective-recapture-2026-12-26.json) keeps the real, synthetic and pending sources separate.

## Reproduction

```sh
python3 -m unittest discover -s tests -p test_orbit_shadow.py -v
python3 -m unittest discover -s tests -q
orbit_s1_source="$(mktemp)"
git show b5470b7:scripts/observe_orbit_shadow.py > "$orbit_s1_source"
python3 scripts/check_orbit_shadow.py "$s1_archive" --runner-source "$orbit_s1_source" --allow-partial --depth-attribution
```

For a new study, first obtain an independent approval tied to the exact candidate direction and current rule versions. Freeze the plan with `trigger_capture="latest_after_gate"`, `implementation_sha256` for the runner, `pricing_code_id` returned by `code_version()`, and the existing configuration digest. Use a new output directory and the original collector's read-only STOP source. The committed registry has no approved directions. The new live window and independent code review have not taken place.
