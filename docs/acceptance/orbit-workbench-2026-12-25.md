# Orbit workbench and public quote coverage

Base `259e85509aba0e397b25bf76699944e675e9582a`. Workbench code `a499eab3587d0fd792e100a5a825122cab55628c`. Event replay code `53256a1b0ac58a56b2becc5041e7ed8991b00b10`. This is a local product and development research candidate. Independent review is pending.

## Browser and product result

On the previous 8767 preview, `GET /api/research/workbench?mode=live` returned HTTP 404. The 8768 observer enables this explicit manual experiment while returning disabled scan and watch controls. Its collector source is the original broad research database opened query-only; the manual history SQLite database is opened in its own dashboard directory. The separate catalog index is a read-only backup of the prior preview's catalog. The public data server sources are Gamma full market/rule lookup and clarification pages, then the CLOB buy books.

| Actual Chrome case | Observed result |
| --- | --- |
| 7838618 → 7838609 | Proven rule direction, stale depth at 17:46:32 Taipei. Exchange timestamps differed by 38.414 s. Preserved rejection and both book receipts. |
| 7838618 → 7838618 | The 17:47:14 sample priced 11.63 shares at $12.0306 including fees. Quote for the requested 10 shares failed the cash minimum. The next observed sample was stale. |
| 7709431 → 1643703 | Independent deterministic rule check for the Nvidia-specific House impeachment event and the general impeachment event. At 17:52:34 the exchange gap was 0.069 s. Ten shares spent $15.7324 including fees, required $15.8024 including $0.07 reserve, and had a $10 normal-resolution floor. Net floor was −$5.8024. |
| 1643703 → 7709431 | Reverse direction rejected at 18:01:23. An unrelated impeachment can satisfy the general market without satisfying the Nvidia-specific one. No books were requested for this rejected direction. |
| Persistence, mobile and demo | From Chrome, open a study, reload the live page, open its ID from history and compare the outcome. The priced politics case fit the mobile modal after fixing table overflow. Demo mode did not expose manual live research. |

The retained policy sample and its full sizing curve recomputed exactly from the saved books, decision epoch, rules and pricing parameters. The workbench performs no real or simulated orders. Economics remain conditional on both buy legs filling and normal binary resolution. Already documented fee rounding, order acceptance, resolution exceptions and execution limitations still apply.

## Public-data findings

The latest eight retained broad scan rounds read before the study had 96 original attempts in this slice. Strict replay found 2 priceable initial books, 86 stale, 7 asynchronous, and 1 failing the cash minimum. All 7 asynchronous cases used one REST batch response. Retained later outcomes included 11 stale and 2 asynchronous recoveries; this version could not recertify their saved pre-quote certificates for the ask-change comparison. These are historical original attempts, not the new sampling cohort.

The fixed-cohort observation ran for **1832.174 wall seconds** and **1832.163 monotonic seconds** (2026-12-25T09:37:04.707923+00:00 to 2026-12-25T10:07:36.882254+00:00). It recorded 90 comparisons on four retained pairs, with 360 pair observations per arm. Each arm used the same rules and price gates. The first and last decisions were 1824.749 s apart. The longest gap was 55.452 s and 2 gaps exceeded twice the nominal 20-second cadence. The last request crossed the nominal 30-minute deadline while waiting on the CLOB. Restricting decisions to the requested window leaves 356 observations per arm and the same 14 strictly priceable observations in each. Both arms had zero qualifying results within the requested window.

| Outcome | Batched REST | Persistent WebSocket |
| --- | ---: | ---: |
| Strictly priceable | 14/360 (3.9%) | 14/360 (3.9%) |
| Positive at the unchanged threshold | 0 | 0 |
| Stale | 191 | 180 |
| Asynchronous | 39 | 39 |
| Policy blocked by unavailable or unresolved market metadata | 110 | 110 |
| Request latency exceeded | 3 | Not measured for pushes |
| Waiting for a depth snapshot | 0 | 17 |
| Book unavailable | 3 | Accounted for under depth snapshot |

Both methods priced the same 14 observations. Among the 233 matched observations with two parseable books from each feed, 233 agreed on both exchange timestamps within 1 ms. The median REST exchange skew in that matched subset was 28.697 s. All 39 asynchronous REST exceptions came from a single batch response with zero local receipt skew. One reviewed pair remained blocked by clarification. A Gamma outage interrupted metadata for other pairs. Those rounds remained unavailable in both arms.

The comparison made 266 configured HTTP attempts, including 94 CLOB batch attempts, plus a WebSocket tape with 5 recorded subscriptions and 2 gaps. HTTP counts are application attempts and exclude native TLS fallbacks inside one attempt. The stream was connected at 84 of 90 sample instants, which is availability at those instants, not continuous runtime. Some subscriptions were rebuilt as the initial comparison harness's selected token set changed during metadata failures. The reusable tool retains the depth subscription across transient Gamma failures while still withholding pricing for a failed metadata refresh. No better rate or production deployment is inferred from that change.

The [public aggregate](orbit-workbench-transport-2026-12-25.json) retains denominators, paired gains/losses, HTTP endpoint counts and canary outcomes.

The 12-call transport diagnostic compared raw Python HTTPS with native curl on the same Gamma market ID. Nine Python requests failed certificate verification where native curl succeeded; three timed out on both paths. The standard project's HTTP client already tries native curl for certificate failures, so this is evidence about the local transport and service interruptions rather than nine avoided application failures. No TLS verification was disabled. The official [order-book documentation](https://docs.polymarket.com/market-data/prices-order-books.md) and [market stream documentation](https://docs.polymarket.com/market-data/realtime-data.md) describe the public sources. Neither polling nor ping receipt advances the recorded exchange time. Three public server-time probes returned in 0.397–0.410 s and were within 0.745 s of the local request midpoint, with a whole-second server clock. Those checks do not explain the tens-of-seconds exchange gaps and do not establish clock agreement throughout the observation.

The separate ~3-minute canary took nine paired samples on two sports relationships. There were 18 pair observations per arm; zero strict fixed-interval quotes in each. Of 16 observations with two parsed books in both transports, all 16 showed identical exchange timestamps. The event-triggered replay covered 16 pair intervals against the retained tape. Seventeen depth frames were processed, two first qualifying event checks were executed, and both produced a strict price with no positive size. No REST constraint received after its event time was used. This was an offline replay of live messages and earlier REST evidence, not execution or promotion of the method into the collector.

The separate mixed-domain canary ran for 480.408 wall seconds and recorded 24 REST batches, 48 pair observations per arm, 4 priceable observations per arm, and no positive results. In the 42 timing-replay-eligible pair intervals, the first qualifying event strategy used 4 price checks and found 4 priceable outcomes. It gained one and lost one against the periodic arm's 4. The recovered timings are real evidence that windows can fall between ticks. The equal net results do not justify switching the default collector strategy. The replay processed 165 depth frames. There was one recorded WebSocket disconnect with a subsequent connection during this canary.

## Reproduce

```sh
python -m unittest discover -s tests -q
python scripts/check_orbit_observer.py
python scripts/smoke_web.py
python scripts/check_hosted_web.py
python scripts/check_wheel.py
node --check polyarb/static/app.js
node scripts/check_orbit_refresh.cjs
python scripts/check_dashboard.py
python -m polyarb --data-dir local/orbit-workbench serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8768 --workbench
python scripts/check_dashboard.py --url http://127.0.0.1:8768 \
  --workbench-pair 7709431 1643703 --screenshots local/workbench-screens
```

Run the final command in a separate shell while the preview runs. On a later date these IDs can resolve, rules can change, and live outcomes may differ. Existing offline tests provide a fixed scale/fee positive control and stale, unsynchronized, rejected and insufficient depth cases. Browser checks verify the research workflow regardless of whether a later price passes.

Use the optional stream dependencies for the public transport observation. Use a new output directory only. This command freezes the original four-pair cohort and records explicit market errors, 20-second joint decisions, separate REST/WS telemetry and summarized attempts.

```sh
mkdir -p local
python scripts/observe_quote_transports.py local/quote-new-window --seconds 1800 \
  --pair 7838618 7838609 --pair 7335969 7335966 \
  --pair 7841579 7841574 --pair 7842215 7842212
python scripts/summarize_quote_transports.py local/quote-new-window --timing-replay
```

The original four-pair run began before the script was consolidated and logged decisions and the stream tape but did not persist each refreshed Gamma response. Its summary can be recomputed from the retained decision rows. The consolidated tool persists the metadata for independent event replay; the short canary and subsequent mixed-domain probe use that format. Local raw SQLite files, depth tape, Chrome profiles and snapshots stay out of Git. The published record consists of counts, minimum public market IDs and associated application checks.

## Remaining gates

No tested automated strategy routinely identifies executable positive snapshots. Market timestamp gaps remain despite successful batch requests, and transport failures can also interrupt the regulatory/rule gate. Retain both conditions separately. Next: preregister held-out live event families and compare event-triggered pricing with fixed cadence on the same retained stream, using no more than one quote check per pair and interval and the same pre-event REST constraints. Report gains, losses, coverage, processing cost and actual qualifying size. Use the existing independent reviewer route when eligible. The recorded 12/26 09:00 Taipei one-shot is for Harness, with the staged daytime budget still pending activation. These measurements do not qualify M4, M5 or live execution.
