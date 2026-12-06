# Maintenance handoff

Standing scope: evidence-driven improvements to this research project, public data and paper trading only. Preserve user edits and historical evidence. Under the user's December 6 authorization, small, well-scoped fixes may be reviewed and merged into `main` once appropriate tests and CI pass, without asking for confirmation each time. Use a `codex/` branch, review the complete diff and exact head SHA, then sync local `main`. This does not authorize deployment, repository permission changes, history deletion, relaxed financial controls or real-money trading.

The Codex local heartbeat is configured for 09:30 Asia/Taipei daily. It requires the Codex desktop environment to run jobs and local/network access to remain available; it is not a hosted 24/7 trading service. The repository's GitHub Actions validate offline behavior on pushes and pull requests; they do not trade or run paid AI scans.

Delivery fixes already made: interval-containment proof; original-exchange no-hit verification; creation-vs-deployment timestamp distinction; minimum cash and share checks; preserved stale/asynchronous quote failures; baseline and semantic rotation; missing local snapshot-ID reconstruction; interrupted-pagination checkpoint preservation; decimal-equivalent stream-level normalization; paper cash reserves; idempotency and consumed-book protection; stale holding marks changed to unknown; final dark interface refresh.

First recheck the final dark dashboard in desktop and narrow layouts when browser approval is available; final visual QA was blocked by two automatic approval timeouts. Do not claim a screenshot was verified until it is.

Next useful experiments, in order:

1. Build a separately labeled full-rule review set, including genuine rejected and ambiguous cases. Measure precision and false-negative recovery before expanding supported templates.
2. Measure REST versus streaming quote freshness and opportunity lifetime for a fixed universe and equal budget. Full snapshot sessions are robust but slower than a properly reconciled persistent stream.
3. Resolve the CLOB-share/Gamma-cash minimum discrepancy against the current unified SDK and official rejection behavior, without weakening cash checks solely to create opportunities.
4. Add observed actual resolution ingestion for paper holdings, including non-binary/disputed states; keep pending payout separate from realized P&L.
5. With a user-configured model endpoint, measure AI's incremental valid relationships and executable net profit against deterministic retrieval. No such advantage has been demonstrated yet.

Do not interpret more scans, more model calls, a larger synthetic gain or a looser timestamp limit as success. Favor fewer correct, reproducible relationships and measured paired-fill completion.


## 2026-12-06 daily check — quote timestamp provenance

- Baseline worktree was clean at `b73faff`; no user edits were overwritten. All 42 offline regressions and three saved real-capture cost replays passed before changes.
- One real-data paper-only scan (`live-b402e6995222`) completed at 2026-12-06T11:27:56.641218+08:00, running 35.239 seconds. It used a 900-market catalog budget plus explicit seeds: 906 total records, 161 eligible, 40 pair checks, 12 valid same-condition observations, zero positive quotes. No cross-market pair passed the full checks and no new paper trade was generated. Both account cash balances/reserves were unchanged. Model calls were zero; no live model credential is configured. Raw observations and logs remain in ignored `local/maintenance/20261206/` and `runtime/`.
- This scan used the delivered code before the correction below. Its latest valid-pair timestamp agrees with its immutable snapshot evidence. The delivery's seven-round benchmark and public historical captures were not regenerated or silently overwritten.
- Found and reproduced a distinct provenance bug: later batches can refresh a token already used in a valid quote; the run summary then read the shared token cache and displayed the newer time. The fixed demo reproduced a reported 16:00:01.500 UTC against quoted snapshots actually received at 16:00:00.500 UTC. Costs and execution freshness checks already used the right books; the defect affected the summary timestamp.
- Freeze the two-leg receipt time when the quote is accepted and derive `latest_valid_pair_at` from those frozen quote records. A regression compares it directly with both immutable book IDs. The new assertion failed on the delivered code and passes after the fix. All 42 regressions, JavaScript syntax, saved-cost replay and localhost API smoke checks pass.
- Final dark-interface visual QA remains outstanding: an isolated synthetic preview started, but the in-app browser initialization timed out before visual state was returned. The preview was stopped; no screenshot or responsive visual verification is claimed.
- Next: review the draft timestamp-provenance PR, and visually check desktop/narrow layouts when browser initialization is available. Do not relax quote freshness or minimum-order assumptions based on today's zero-opportunity sample.

## 2026-12-06 routine-fix authorization update

The user explicitly authorized merging PR #1 after verification and directly updating future small fixes after they pass review and validation. This supersedes the initial no-automatic-merge maintenance instruction; the original delivery's research results and financial authorization are unchanged. PR #1's code diff was reviewed, all 42 local regressions and the localhost API smoke check passed again, and Python 3.11/3.12/3.13 CI passed for its original head. Any subsequent documentation-only head update must also complete CI before merge. The GitHub PR records the final merge state and commit.

## 2026-12-06 fixed-cohort forward study

The user requested 10–20 reviewed cross-market pairs, persistent depth collection, minimum-order clarification and several days of real forward paper results. Implemented a separate frozen 15-pair/11-market BTC cohort (one dependent event family), public clarification pagination and rule-change blocking, persistent reconciled/taped WebSocket depth, capped local retention, connected-time/gap accounting, primary versus strictly isolated shares-only sensitivity, normal CLI replay/inspection, and dashboard progress. Existing financial limits remain intact. Fifty-four offline tests plus normal localhost smoke pass; CI and final remote state must be checked at the PR head before merging. The public short validation is explicitly not a multi-day result; see FORWARD_STUDY.md.

Standing research priority: inspect `runtime/forward/` with `python -m polyarb forward status`, compare valid-pair coverage, cost/minimum blockers, positive observations versus sampled episodes, actual paired paper fills and single-leg exposure. Preserve the frozen cohort/configuration/horizon and local raw tape. If the local worker died before its stored end time, diagnose and resume the same command rather than resetting the study or counting sleep as collection. An expired horizon needs a separately named follow-on study and an honest report. This daily maintenance remains ongoing research, not a promise of uninterrupted hosted collection. Model credentials are absent and unnecessary for this exact numeric cohort; only ask for a user-configured endpoint when evaluating AI's incremental value. Next additions should follow observed bottlenecks; current venue cash-minimum enforcement remains partly unresolved.

The ongoing study was launched on December 6 at 12:52 Asia/Taipei, with its original horizon December 9 at 12:52. Local PID/commit identity is in ignored `runtime/forward/launch.json`, and current heartbeat is in SQLite. Git upload on this host recovered with command-scoped `-c http.sslBackend=secure-transport -c http.version=HTTP/1.1`; TLS validation remains enabled. The local dashboard is served on port 8765. Do not infer that this launch time equals valid executable coverage.

## 2026-12-06 cloud preparation and readable dashboard

The user requested laptop-independent cloud collection and a clearer page. Built a one-service Render blueprint and supervisor with protected read-only UI, persistent disk, restart/resume, separate 72-hour study rollover and global retention cap. No cloud account, CLI credentials, SSH host configuration or repository deployment secrets were present. Render was suggested and an asynchronous account/budget question was sent; no cloud resource has been created and no spending approved at this stage. Do not report this as deployed. Next: after confirmed connection and approved budget, inspect the account, validate the blueprint, provision the single reviewed service, verify advancing live samples and disk persistence across restart, then retire the local collector while preserving its independent record.

The UI now defaults to real data, leads with an evidence-supported conclusion, translates blockers, separates active studies from old scan accounts, and hides raw records behind drill-down. New desktop/mobile/relationship screenshots were actually rendered and inspected using an isolated headless Chrome profile after the in-app browser failed to initialize. Local project checks cover source labels, all navigation, preserved expanded proof, teaching mode, mobile width and JavaScript errors. Hosted-mode smoke verifies anonymous health, login requirements and disabled mutation endpoints. Model credentials remain unnecessary for the current cohort.
