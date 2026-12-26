# Orbit benchmark rules and prior-sample admission · 2026-12-25

The Workbench distinguishes contracts satisfied by any qualifying result from those that select the next eligible model. It preserves the exact market versions, both possible start markers, the shared metric, and a counterexample at the selected threshold. These new rule assessments do not authorize book requests before independent review. Official clarifications keep their own gate and now appear next to the outcome.

| Existing catalog lead | Evidence observed in Chrome | Effect on price admission |
| --- | --- | --- |
| OpenAI Humanity’s Last Exam, 65% vs 60% | Both current rules use HLE Accuracy with the same fallback. The 65% leg opens later under both retained markers and has the same cutoff. A qualifying score of 62% makes the reverse basket pay zero. | Forward pending independent review. Reverse rejected. |
| Google Gemini Pro debut, 45% vs 40% | Both legs have an official clarification about the model’s name or identifier. The current rule versions therefore differ from the retained empty-clarification pins. | Live review held for clarifications. The offline example illustrates how different first eligible models can invalidate numerical nesting. |
| Claude Sonnet debut, top 5 vs top 10 | Both contracts refer to the next eligible entry. The stricter contract has an earlier creation and opening timestamp, so the two rules have not been shown to select the same model. A shared rank of 8 witnesses failure of the reverse direction. | Forward remains missing selection evidence. |

[Contract source for HLE](https://agi.safe.ai/), [official HLE scoring context](https://labs.scale.com/leaderboard/humanitys_last_exam), [contract source for Text Arena](https://arena.ai/leaderboard/text/overall-no-style-control), [Polymarket clarification documentation](https://docs.polymarket.com/market-data/market-details).

Chrome selected live markets and reopened all four stored records. It also checked that the Gemini result shows both saved official clarifications without another public request. The first Sonnet browser attempt produced no saved study. A later attempt after the normal cooldown returned the saved selection result. The four saved studies made 12 public metadata reads and no book requests. The [aggregate](orbit-selection-admission-2026-12-25.json) contains the study IDs, public rule versions and timestamps.

## Previous research changes holdout admission

The same 21,335-record frozen catalog was screened first with the collector exclusions and the S1 plan, then with the observed H1–H4 transport reports and their original metadata receipts. Five previously observed market IDs no longer in the current catalog were mapped from archived receipts. All observed IDs in the supplied reports had an event mapping in the strict run. Later receipts and mismatched market IDs are refused.

| Rule-proved events in the fixed comparison | S1 plan only | S1 plus H1–H4 receipts |
| --- | ---: | ---: |
| In collector quote history | 11 | 11 |
| In separate studies | 4 | 5 |
| Eligible to consider for a new study | 1 | 0 |

The difference is NVIDIA FY2028 Q1 revenue guidance, event `1508525`. H3 already checked `7590471` and `7590470` 15 times per transport with four priceable observations per arm. It cannot re-enter a test designed for unquoted events. The inventory covers the supplied experiments and public event IDs. It does not establish completeness for all historical data or independence of economic facts across different public event IDs.

## Reproduction

The original cold-base regressions failed before the check was added. All 437 tests and the browser, HTTP and clean-wheel checks passed on the candidate. Existing reports and the frozen catalog stay local. The original S1-style command without prior reports still reproduces the original screen. The strict command below verifies the additional archive coverage.

```sh
python -m unittest discover -s tests -p 'test_benchmark_rules.py' -v
python -m unittest discover -s tests -p 'test_orbit_holdout.py' -v
orbit_args=()
for study in H1 H2 H3 H4; do
  orbit_args+=(--prior-report "local/orbit-live-workbench/${study}-one-check.json")
  orbit_args+=(--prior-metadata "local/heldout/${study}/metadata.ndjson")
done
python scripts/check_orbit_holdout.py local/orbit-live-workbench/Expanded-frontier-20261225/frozen-catalog.json \
  c477f843ea7764ed0c918fb95b2fa13ae00db26de07bf877749bdc33b7fb4e13 \
  --prior-plan docs/acceptance/orbit-v1-shadow-S1-plan.json "${orbit_args[@]}" --strict-history
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8778 --workbench-saved-clarification d3370021932c41bd8a6aadc2f669c25b
```

The archive scripts accept absolute paths when the collector observations and the business worktree are located separately. Independent business review and the new-family pricing comparison remain pending.
