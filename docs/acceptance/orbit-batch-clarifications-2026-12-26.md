# Orbit · Shared clarification reads · 2026-12-26 Taipei

## Cause and fix

Workbench requested each leg's official clarifications independently but reserved only one transient retry for the whole study. Two simultaneous failures could leave one leg unchecked even if that retry succeeded. The previous NDAA study recorded two closed clarification connections and one retry. Polymarket's official endpoint supports repeating the market ID query parameter to read multiple markets. [List market clarifications](https://docs.polymarket.com/api-reference/markets/list-market-clarifications)

Workbench now requests both explicit IDs in one clarification read. It partitions rows by the returned market ID, rejects any unrelated market or repeated record, and follows pagination to completion. The receipt preserves the scope and summaries of the actual response pages. An empty shared response and an empty individual response give the same per-market rule certificate. One short shared retry, rate-limit handling, manual clarification review, and pricing gates continue to apply. Other collector and trial code paths still use the existing individual reader.

## Real paired comparison

At 01:02 Taipei two control pairs and two passes per arm were registered before the public reads. Both arms used one combined market metadata request and the same shared retry limit. The only difference was separate or combined clarification requests. The second pass reversed the arm order. The FY2027 NDAA pair tested empty results. The Gemini Pro pair tested one official clarification on each market.

| Measure | Separate clarifications | Shared clarification read |
| --- | ---: | ---: |
| Both exact frozen rule versions returned | 3/4 | 4/4 |
| Gamma requests | 13 | 8 |
| Transient retries | 1 | 0 |
| Median elapsed time for the 4 studies | 6.056 s | 3.097 s |
| CLOB requests | 0 | 0 |

The unsuccessful Gemini control had two connection closures. Its only retry recovered one leg. The batched arm recovered both exact current clarification sets in both passes. These four paired observations support the request reduction and isolate the specific failure mode. They cannot establish general service reliability, quote freshness, or profitability. The unchanged exact rule versions and full attempts are in the [frozen plan and public results](orbit-batch-clarifications-2026-12-26.json).

## Acceptance

- On the original coded behavior, the new shared-retry and complete-partition behavior tests failed. Both pass now. The regression suite also verifies that rows for other markets block quoting, that one retry is the limit, and that an empty batch leaves the per-market certificate identical to the old path.
- In a real Chrome session at `http://127.0.0.1:8785`, Workbench ran a rule-only check on Gemini markets `3212720 / 3212719`. It showed the actual combined clarification request and one saved clarification on each leg. The price gate returned `clarification_requires_manual_reaudit`. Result `35170b415c25498a97e7adc0e5514636` survived reload, and the mobile layout passed without horizontal overflow. There was no book evidence or request.
- The 481-test suite and clean wheel smoke checks passed. Independent review is pending. The original collector and history were left in place.

## Reproduce

```sh
python3 -m unittest discover -s tests -p test_workbench_metadata_recovery.py -v
python3 -m unittest discover -s tests -q
node --check polyarb/static/app.js
python3 scripts/check_wheel.py
```

The comparison harness is `scripts/compare_workbench_metadata.py`. It accepts an original plan and an existing read-only collector STOP source. Repeating it makes a new observation against live conditions. The original test and original receipts remain archived. For a Chrome check on a local preview, use `scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8785 --workbench-pair 3212720 3212719 --workbench-rules-only --workbench-metadata --workbench-clarification-batch`.

The next gate is an independent decision on a frozen cross-market rule proposal. Once admitted, repeat the preregistered matched price comparison using the existing freshness and synchronization constraints.
