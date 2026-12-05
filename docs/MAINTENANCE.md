# Maintenance handoff

Standing scope: evidence-driven improvements to this research project, public data and paper trading only. Preserve user edits and historical evidence. New work uses a `codex/` branch and may open a draft PR; no automatic merge, deployment or real-money authorization.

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
