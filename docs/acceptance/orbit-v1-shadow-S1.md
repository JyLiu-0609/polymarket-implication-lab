# Orbit S1 · prospective quote timing checkpoint

S1 used public Gamma market and clarification records and a shared Polymarket CLOB WebSocket in a separate store. The fixed plan registered at 2026-12-25 11:58:15.790901 UTC predated the requests. It names four distinct economic anchors previously studied in development. All four directions passed the current metadata, rule binding and binary checks at admission. No account, orders, model calls or collector writes were involved.

The comparison assigns one check per arm per pair in each 20-second slot. The baseline checks at the scheduled endpoint. The other arm spends its check when there is a newly received synchronized pair. If no trigger has spent the slot, it shares the endpoint check. A fired trigger consumes the slot even when complete pricing rejects it. Both arms reuse the same constraints and stream and keep the same quality and economic requirements. This isolates decision timing. It does not compare REST and WebSocket transports.

| Measure | Observed |
| --- | ---: |
| Requested observation | 240 seconds |
| Completed observation slots | 7 of 12 |
| Planned pair intervals per arm | 48 |
| Completed pair intervals per arm | 28 |
| Priceable completed intervals, scheduled / trigger policy | 0 / 0 |
| Rejected as stale / asynchronous, in each arm | 24 / 4 |
| Checks advanced by a synchronized signal | 0 |
| Positive conditional quotes in completed intervals | 0 |
| Shared public connection / depth messages | 1 / 44 |
| HTTP attempts | 17 (eight metadata, eight clarifications and one shared constraints batch) |

Wall clock from start to final report was 1,083.175 seconds. The process reported 158.190 seconds of monotonic observation time including closeout. Exactly 140 scheduled observation seconds completed. Remaining intervals are missing. The local power log recorded Maintenance Sleep at 20:00:57 Taipei and DarkWake at 20:16:24. The process logged a wall/monotonic mismatch and closed at 20:16:27. The documented sleep/wake interval overlaps the gap. The study outcome is **clock discontinuity**. Keep the preserved prefix and full denominator. No conclusion about an uninterrupted run follows from S1.

[The aggregate](orbit-v1-shadow-S1-result.json) retains the outcome and per-case rejection counts. The local verifier recalculated 28 unique decisions from the saved books and matched 18 distinct book records to the recorded WebSocket frames. Shared decisions were counted once for recomputation. It uses the existing pricing engine and depth reducer. This verifies consistency of the saved evidence. It does not prove every feed event arrived or that a check was the earliest theoretically possible trigger. The previous H4 replay reported an improvement, driven mostly by repeated economics in one family. S1 supplies no new empirical support for enabling the trigger policy. Continue to classify missing synchronous evidence separately from pricing that ran and found no positive size.

In the 28 completed endpoint checks, all 14 unemployment and WTI checks had two old exchange timestamps. All seven Gemini checks had at least one old stamp. Anthropic was the only pair with four endpoints where both stamps were fresh, and its exchange-time gap exceeded two seconds in all four. These clock observations explain the recorded first rejections. They do not determine the universe of timely states between checks or the economic outcome if the same books were newer.

[The next offline shortlist](orbit-v1-unquoted-deadline-screen.json) records actual rules and reasons from the earlier 18,411-market archive, one candidate in each of politics, geopolitics, business and technology. None of the four event IDs was in that archive's already-quoted set. The deterministic checker returned needs review in all eight directions. For the sanctions and product-release rules, market creation is the explicit lower bound. The early-end contract starts 0.889961 seconds and 0.776208 seconds earlier respectively. Within that earlier interval, the forward claim needs specific historical evidence. The separate IPO rulebook was subsequently retrieved from the official link, hashed and read across all three pages. Both current contracts retained their pinned rules. The June pricing deadline and its four-day publication cutoff sit inside the corresponding December deadlines, with the same qualifying offering rules. An eligible August IPO supplies a reverse counterexample. The forward logic is developer evidence, pending independent review and a certificate that binds the live external rulebook bytes. No quote request was made for this pair. The French election pair needs confirmation of the interpretation of the settlement window and its two qualifying paths. These findings are offline screening results. None authorizes pricing, none supplies a complete S2 cohort, and the Google example shares a named company with a previous pilot.

## Reproduction

Use the existing observation archive in a separate local store. The default audit rejects S1 because the window did not close. The explicit partial audit keeps all 48 planned intervals and validates only the observed prefix.

```sh
orbit_s1_source="$(mktemp)"
git show b5470b7:scripts/observe_orbit_shadow.py > "$orbit_s1_source"
python scripts/check_orbit_shadow.py local/orbit-live-workbench/S1-shadow \
  --runner-source "$orbit_s1_source" --allow-partial
python -m unittest discover -s tests -p test_orbit_shadow.py -v
```

For another live study, use a new preregistered plan, a new output directory and a suitable uninterrupted host window. Review the existing STOP store first. This does not resume or extend S1.

```sh
python scripts/observe_orbit_shadow.py <new-plan.json> <new-isolated-directory> --stop-source <existing-collector-directory>
```

Next checkpoint: freeze previously unquoted economic anchors across different domains and screen their complete rules before pricing. Freeze family and preflight exclusions independently of prices. Run a new intact paired window only after host and existing budgets are suitable. Report novel proofs, missing quotes, matched gains and losses, and distinct feasible economic states by family. Independent review remains pending. No runtime changes or launch settings were applied.
