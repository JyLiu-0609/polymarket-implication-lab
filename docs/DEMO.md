# Five-minute reproducible walkthrough

Run `python3 -m polyarb demo`, then `python3 -m polyarb serve`. No credentials, network, or real funds are needed. The dashboard starts in the real-data overview. Click **演示数据** to enter the fixed synthetic teaching replay, then open **扫描与审核档案** to inspect candidate evidence.

1. **Opportunity ledger:** select the synthetic BTC 150k ⇒ 100k case. Read both complete rules; the observation interval of A is contained in B. The displayed 80-share ideal snapshot is a sizing calculation, while sequential execution is capped at 20 shares.
2. **Position calculator:** enter 20 shares. The frozen quote spends $18.095, reserves $0.12, and has a conditional net floor of $1.785. Expand the ask fills, per-leg fees, timestamps and four-state payment table.
3. **Rejected / unresolved:** inspect the ceasefire-agreement case. An agreement before year-end can take effect next year, so A=1, B=0 and NO(A)+YES(B)=0. The historical BTC window mismatch remains unresolved in the purely offline demo; its original-exchange proof is a separate live-data artifact.
4. **Paper accounts:** lenient execution buys 20/20 shares, spends $18.095 and receives $20 in an explicitly synthetic A=0/B=0 settlement: $1.905 realized *synthetic* P&L. Conservative execution buys 20/10 as second-leg depth contracts, spends $12.5703, retains 10 unhedged shares, and has only a $10 conditional pending floor. Its initial bid mark is −$0.7396; realized P&L is $0. Buffer reserves are not an actual expense.
5. **Trace and export:** inspect discovery → review → quote → plan → fills → mark → synthetic settlement. Export the JSON. Rerun `demo`: the same fixed plans are idempotent and do not debit the accounts a second time.

Switch to **real data** only after `python3 -m polyarb scan --paper`. The live view shows the last stored scan and its sampling time; a scan button starts another bounded job. `run --paper` is the separate continuous worker. A fresh clone has no private runtime scans; `replay-live` reproduces the published delivery snapshots without pretending they are current.

This walkthrough is the repository's compact interface demo. Visual browser inspection was performed on the first interface and its paper-account view. The final dark redesign was implemented after the user's feedback; browser re-verification was blocked by two automatic approval timeouts, so no final screenshot is claimed. HTTP/API and calculation verification are recorded separately in ACCEPTANCE.md.
