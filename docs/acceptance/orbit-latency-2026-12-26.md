# Request latency and overlapping clock failures

The eight most recently completed surveys at 14:29:34 Taipei on December 26, 2026 had initial snapshots from 14:13:41 through 14:27:50. The last stream ended at 14:28:50. This convenience sample is separate from the earlier eight rounds used for the [threshold investigation](orbit-boundaries-2026-12-26.md).

There were 98 paired attempts including 96 revisits. Both first pairs referred to thresholds on one already monitored film score. The recorded initial counts sum to 3 priced. The published counts sum to 13 priced and no positive result. The final first blockers were 55 stale, 12 asynchronous, 10 over the request limit, 4 outside size/cash constraints, 2 empty offers and 2 unavailable books.

## Could a faster response alone suffice?

All ten latency blocks were from the 14:18:09 snapshot. Their first REST records shared the same batch send and receipt timestamps. Treat these as ten pairs in one timing incident. The code previously displayed a generic delay message and omitted the clock evidence for this class. Now the current case and archived review show the clock limits and affected legs. The rolling review filter opens a recorded attempt. Missing or incompatible records do not authorize inference.

Six pairs already exceeded the 30 s age limit at send. Of the other four, one failed the 2 s exchange skew limit. Thus seven also had other timing barriers in those snapshots. One of the seven lacked the original minimum share depth on B. The other three passed these two checks and the share depth check. They still failed the 5 s request limit. This does not imply that they could have priced or that faster transport would have returned the same books. Reported offsets come from two clocks. A negative offset means the exchange timestamp was later than send.

These derived offsets in seconds were rounded after testing full precision. All ten durations were 6.428 s at this precision, with no receipt skew. To reproduce the overlap count without an archive, run the following Python snippet.

```python
offsets = [(176.552,7.971), (99.686,164.117), (-0.909,-1.201), (155.304,153.077),
           (18.574,0.446), (17.522,16.554), (68.270,18.840), (190.937,57.270),
           (44.678,46.245), (20.528,20.528)]
print(sum(max(a,b)>30 for a,b in offsets))
print(sum(max(a,b)>30 or abs(a-b)>2 for a,b in offsets))
```

Only the original snapshots support verifying the timestamps or depth. No retry, revised pricing decision or live experiment occurred. Test a possible speed improvement on future equally budgeted paired observations only after authorization. Report losses to concurrent age and skew gates separately.

## Checks on 561d56aa387780d7ac6e03f51f80e369fb9e255b

The previous candidate accepted inconsistent rule and queue versions for clock diagnosis. The first targeted run failed one test and raised two errors on missing diagnostic fields. A separate changed-review-ID copy also failed before the additional binding check. The unchanged pair remained readable after repair.

```sh
python3 -m unittest discover -s tests -p test_timing.py -v
python3 -m unittest discover -s tests -v
python3 scripts/check_wheel.py
node --check polyarb/static/app.js
```

12 targeted and 604 total tests passed, including boundary, unknown, mismatched version and unmeasured cases. Wheel checks and syntax passed. In a temporary replay of the retained round, in-process GET handlers returned 10 traces and rejected 10 altered review keys. The JS rendering function was checked separately under Node. No market or model request was made.

The two local browser approval attempts timed out before launch. An actual click-through of the new filter remains **pending**, separately from the preceding Market Explorer checks and independent review. With a local observer retaining a latency-blocked survey, run `python3 scripts/check_dashboard.py --chrome-pipe --url "$ORBIT_OBSERVER" --slow-response`. The isolated replay contains only the original affected round and the inputs needed for that verification. It is unsuitable for current-market claims.
