# Replaying a saved price in Orbit

Open **双腿研究台 → 研究历史 → 只看有报价的记录**. Select an observation. **用当时的卖盘试算** uses both original sell books and the archived decision time. Change the quantity to see capital, conditional net floor and per-level costs. The separate live controls at the top request current data.

### Reproduction boundary

At `638f548`, the detail reader accepted an edited net floor on both priced records in the local 27-study history. With a fresh in-memory copy per change, the old reader accepted 14 of 14 edits, and `bf2e128` rejected all 14. Changes covered net floor, fees, requested-size failure, snapshot reference, missing second book, proof verdict and displayed age. All original bodies remained readable. The other 25 histories lack priced REST results. They cannot be resized.

Detail reads verify the bound ID and summary. For an archived price the reader reconstructs the conditional proof, snapshot digests, timing, grid, requested size or failure, fees and payoff from stored inputs. The history filter indexes recorded statuses. Only opening a price checks the evidence. An internally consistent record does not authenticate the source, prove the real timing of the observations, check later clarifications or establish live execution. The replay uses the installed evaluator and fails closed when it cannot reproduce the old decision. The original records are left in place.

### Two real saved observations

The grid checker uses a separate arithmetic loop with integer quantity steps and Decimal fees. It ran over 0.01 through 1,000 shares at 0.01 intervals on each archived snapshot. It checks the feasible interval, count and highest net floor against the stored optimizer. This is a developer-side numerical check. Independent review is pending.

| Archived legs | Feasible shares | Feasible sizes | Best net floor | Example resized trade, including fees and reserve in the floor |
| --- | ---: | ---: | ---: | --- |
| Treasury 8029977, NO and YES | 15.64–76.45 | 6,082 | −$2.60070 | 20 shares, $23.8708 spend, −$3.9908 floor |
| Anthropic 7715957 NO and 7715956 YES | 22.73–93.00 | 7,028 | −$1.72475 | 25 shares, $26.7500 spend, −$1.8950 floor |

Both original 12-share requests failed the minimum cash rule. The Treasury observation was made on Dec 26 at 02:39:11 Taipei and the Anthropic observation on Dec 25 at 21:56:43 Taipei. The quantity sweep varies size on two historical observations. It adds no independent events, quote requests, forward observations or simulated fills. A 25-share study exceeds the captured 20-share single-leg exposure cap.

```sh
python3 -m unittest discover -s tests -p 'test_workbench_reprice.py' -v
# Local-only. Supply the original workspace and a record ID from its history.
python3 scripts/check_workbench_grid.py "$workspace" "$study_id"
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8788 \
  --workbench-saved-price "$study_id" --check-reprice 20 23.8708 -3.9908
```

The Chrome example uses the Treasury record. For the Anthropic record use its ID and `--check-reprice 25 26.7500 -1.8950`. Local records and raw book depth are excluded from Git. The public regression tests use synthetic fixtures including a positive decision, minimum-order rejection, retake, missing evidence, changed identity, clock and calculation mismatches.
