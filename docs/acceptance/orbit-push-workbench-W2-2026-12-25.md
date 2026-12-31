# Orbit Workbench · public push and REST timing comparison

The local Workbench can compare a captured push snapshot with the subsequent real REST batch after the same synchronization cue. The regular study result still comes from REST. The optional push estimate uses the same rule, exchange and receive freshness, maximum skew, fee, minimum order, depth, and risk conditions. It retains bounded source frames for offline replay. Relevant increments must descend from a numbered snapshot with continuous sequence. A pair of complete matching snapshots can be replayed without inferring missing incremental events. A failed or oversized push recording remains a diagnostic. It cannot replace a missing REST result.

The market WebSocket supplies snapshots and updates. The initial public REST response supplies each book's instrument identity and trading constraints. The follow-up REST batch gets its own decision timestamp. The two estimates can therefore differ in captured economics. [Official Market Channel](https://docs.polymarket.com/api-reference/wss/market) · [Official bulk order book endpoint](https://docs.polymarket.com/api-reference/market-data/get-order-books-request-body).

## Preregistered W2 on known cross-contract cases

[The plan](orbit-push-workbench-W2-plan.json) was saved before the first Workbench request. It defined two visits each to the impeachment, Werwulf score, and Anthropic guidance controls. All six visits reached the application with the exact registered rule hashes. Wall time from the first request handled to the final recorded result was 102.440 seconds. This is a transport follow-up on known economic anchors. It is separate from the still-pending new-family holdout.

| Measure | Result |
| --- | ---: |
| Scheduled and recorded visits | 6 / 6 |
| Exact rule-pin matches | 6 |
| Initial REST rejected for age / skew | 3 / 3 |
| Total WebSocket frames seen within the six separate windows | 7 |
| Synchronized signals before timeout | 0 |
| REST retakes triggered | 0 |
| Matched push vs REST pricing points | 0 |

Each visit closed its eight-second watch without a qualifying synchronization cue. The three age rejections were two impeachment observations and the second Anthropic observation. The skew rejections were both Werwulf visits and the first Anthropic visit. Those initial exchange gaps ranged from 7.082 to 19.823 seconds against the existing 2-second gate. The push-versus-REST effect is **unknown** in this cross-contract sample because neither arm reached a matched follow-up point. These six visits add no evidence of profit. Repeating them does not count as discovering new events.

## Separate same-condition technical control

A read-only pool snapshot ranked eligible binary markets with a supported fee schedule by recorded 24-hour volume. The top market was fixed before requesting its books, outcome ID `7905910`. This did not use quote results for selection and is excluded from the six visits. Both complete outcomes arrived together in one snapshot. REST confirmation finished 0.974 seconds after receipt of that push. Each confirmed REST book was 0.407 seconds old based on its exchange clock.

| Source | Best paired shares under the existing sizing policy | Conditional net floor |
| --- | ---: | ---: |
| Captured WebSocket | 55.43 | −0.83992 |
| Subsequent REST batch | 56.18 | −0.78206 |

Both sources were priceable and neither had a positive size. These different sizes are snapshots of changing economics. They do not compare two fills. Replaying the saved WebSocket frames produced the identical study digest and an offline recalculation of the saved REST books produced the same sizing result. The aggregate retains timings and sizing parameters. Full public raw frames and local study history are separate from Git.

## Workbench browser and offline evidence

An isolated Chrome run selected the new comparison option, verified that synchronization was enabled and reopened the stored result. The real browser call reported a Gamma metadata timeout, surfaced and preserved by the page. Three subsequent attempts to obtain a browser success on the same case stopped in Chrome page debugging before any Workbench POST. The six registered localhost API visits did reach the actual book and stream endpoints. The screenshot and test therefore verify the actual browser option and unavailable state. The separate technical control supplies the successful real push comparison. The new code keeps order-size, price thresholds, origin checks, and existing read-only role restrictions. Original collector processes were only queried read-only.

One regression reproduced the absence of a comparison result on `7404804`. Five targeted tests cover numbered and unnumbered changes, study evidence tampering, the capture cap, and separation of a successful experimental study from a blocked REST quote. The complete 409-test Python suite, normal and hosted HTTP smoke checks, and isolated offline Chrome dashboard passed.

```sh
python -m unittest discover -s tests -p test_workbench_push_study.py -v
python -m polyarb --data-dir local/orbit-live-workbench/Push-study-W2 serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8774 --workbench
python scripts/compare_workbench_push.py --port 8774 \
  docs/acceptance/orbit-push-workbench-W2-plan.json
python scripts/check_dashboard.py --url http://127.0.0.1:8774 \
  --workbench-pair 7298990 7298986 --workbench-push-study
```

The technical control can be repeated separately with `scripts/compare_workbench_push.py --control-stop-dir <existing-collector-dir> <technical-plan.json>`. The original market may expire, and every new attempt sees different displays. Check the local STOP switch and authorized observation window before live tests.

Independent review of the new comparison remains pending. A representative prospective trial still requires newly admitted proven families and an intact observation window. The W2 evidence points to the observed absence of simultaneous eligible input for these cross-contract controls. It does not determine market-wide supply or improve the proof count.
