# Orbit · Treasury, Artemis III and the S2 transport control

The Workbench can check and save current public rules without requesting books. Actual Chrome verification on the isolated local observer selected both contracts through the catalog, read their current Gamma clarification status, saved the result and reopened it after a refresh. The five cases below were registered before the requests. The observer had no scan or continuous collection controls. The original collection database was opened read-only.

| Public markets, A ⇒ B | Saved outcome | Book requests |
| --- | --- | ---: |
| Treasury daily two-year yield ≥5.00% ⇒ ≥4.95% | Shared observation and window checked against current rules. Independent review of the first-published data, clearly erroneous rate corrections and early settlement is pending. | 0 |
| Artemis III by June ⇒ by September 2027 | Full wording agrees after replacing the date. Both market openings agree, while the June contract was created 0.543525 seconds earlier. The applicability of that interval is unresolved. | 0 |
| Treasury 5.00% market ⇒ itself | Same-condition complement verified. Rules-only mode completed without requesting market depth. | 0 |
| Treasury ≥4.95% ⇒ ≥5.00% | If the maximum valid observation is 4.95%, A is YES and B is NO. The basket pays $0. | 0 |
| Artemis III by September ⇒ by June | If the only qualifying launch is August 1, A is YES and B is NO. The basket pays $0. | 0 |

The Treasury contracts refer to published daily par yield curve rates, with the same Jan 1 to Dec 31 2027 observation dates. The contracts require first-published figures with a correction exception and a shared Jan 7 2028 missing-data cutoff. Treasury describes the published daily measure and its inputs. The calculation here does not substitute an intraday quote for that observable. [U.S. Treasury methodology](https://home.treasury.gov/policy-issues/treasury-borrowing/interest-rate-statistics/treasury-yield-curve-methodology).

The Artemis contracts use successful liftoff from the launch pad, corroborated by official NASA video and secondary sources if needed. The public mission page provides context. A schedule is insufficient evidence for an exact historical validity interval. [NASA mission page](https://www.nasa.gov/mission/artemis-iii/) · [Source named in the rules](https://www.youtube.com/nasa).

One separately registered Chrome check also exercised the existing price action on the same Treasury market. It saved two actual sell books and a negative conditional curve. The best point was 23.81 shares with a net floor of −$1.16465. Reload reopened that record. This check is outside the planned S2 denominator.

## Fixed public REST and WebSocket control

[The preregistered plan](orbit-s2-transport-control-plan.json) used one same-condition YES + NO basket for each of two different events. Both transports used the same gates and a planned 30-minute window. REST allowed at most one four-token batch per minute, without fallback or retries. Pending cross-market relationships were excluded. Rules and clarified status were checked against current public metadata.

The trial recorded minute 0 and then stopped on the two-second wall/monotonic discontinuity guard. The process recorded 946.095 seconds of wall time and 16.052 seconds of monotonic time. The host power log records maintenance sleep at 22:44:37 and dark wake at 23:00:09 Taipei time, consistent with the 930-second difference. Only those power-event timestamps are retained in the public evidence. Each transport had 2 of 60 planned case-slots observed and 58 unobserved. Total official HTTP calls were one book batch and four metadata calls.

| Technical control, slot 0 | REST | WebSocket |
| --- | --- | --- |
| Treasury 5.00% | Both legs aged 22.416 seconds, conditionally priceable. Best recorded net floor −$3.62070. | Waiting for depth at decision time. |
| Artemis III June | Both legs aged 399.593 seconds. Rejected as stale. | Waiting for depth at decision time. |

The WebSocket connected and received a frame with all four book snapshots 0.821 seconds after the recorded decision. Offline inspection matched the WebSocket snapshots to the same four market tokens returned by REST. All four exchange timestamps matched exactly. Artemis was already 400.414 seconds old when the push arrived. For this sample, using the initial WebSocket snapshot would not make the exchange timestamp fresher. The delayed frame cannot supply the missing simultaneous comparison. Valid pricing improvement, external outage attribution, new cross-market priceability and profitable size remain unestablished. The interruption stays in the denominator and the trial stays closed. [Observed aggregates and study IDs](orbit-treasury-artemis-S2-2026-12-25.json).

## Reproduction and checkpoint

Four targeted product checks reproduced a failure in the old implementation. The previous driver also lacked the fixed-plan and clock-guard entry points. The candidate passed all 449 offline tests, the frontend syntax check, local and hosted HTTP smoke tests, and the four clean-installed offline wheel commands. Chrome verified all five live paths, including history after reload, the mobile layout and the absence of collector controls. Independent business review remains pending.

```sh
python -m unittest discover -s tests -p 'test_treasury_artemis.py' -v
python -m unittest discover -s tests -p 'test_quote_transport_control.py' -v
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8780 \
  --workbench-pair 8029977 8029976 --workbench-catalog --workbench-rules-only --workbench-treasury forward
```

The browser command needs an enabled local Workbench observer, catalog entries for the two public IDs, current network access and websocket-client for the Chrome driver. A future full-duration comparison needs its own registered plan and distinct data directory, a host with a known uninterrupted window, and prospective recording of connection phase and deadline for every slot. Keep cold connection time visible. Only a cross-market cohort with completed independent rule review and strict previous-study exclusion can support business pricing acceptance.
