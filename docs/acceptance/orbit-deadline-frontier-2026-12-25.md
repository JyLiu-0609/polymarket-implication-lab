# Orbit deadline candidates · frozen catalog replay

The existing retained frontier retrieves reviewed rule predicates and parallel numeric thresholds. It missed same-event contracts that varied only by a calendar deadline. The updated frontier compares normalized deadline titles and complete rules. Other dated clauses, external links, and settlement settings remain significant. A known exact rule anchor from another quoted or retained event ID cannot create a fresh nomination. This alias check applies to anchors identifiable from the retained rules.

The researcher sees the earlier and later contracts as a pending lead in the Candidate Explorer. The Workbench can receive both IDs. The archive provides no authorization to price them. Earlier expiry alone does not establish a logical implication. Start windows, source events, disclosures and exceptions may still break it.

## Frozen comparison

[The preregistered plan](orbit-deadline-frontier-plan-2026-12-25.json) fixes the catalog digest and four passes with 12 slots per pass in each arm. The source was observed at 2026-12-25 10:31:49.478275 UTC. Its 18,411 market records included 10,000 inside the existing metadata retention window. After binary eligibility and category scope, each arm searched 183 markets. Previously quoted event IDs and the listed development pilots were excluded.

| Measure | Existing | With deadline retrieval |
| --- | ---: | ---: |
| Pending event IDs in pass 1 | 8 | 11 |
| New IDs in passes 2, 3 and 4 | 0 / 0 / 0 | 0 / 0 / 0 |
| Original numeric-threshold proposals retained | 8 | 8 |
| Exact deadline anchors proposed | 0 | 3 |
| Observed sectors among proposals | 1 | 2 |
| Verified proofs | 0 | 0 |
| Book requests and model calls | 0 | 0 |

The raw archived market set contains 5,003 sports and 4,516 unclassified records. Among explicit non-sports and non-crypto domains, all 115 eligibility exclusions were attributable to the unchanged market gates, including 105 markets with unsupported or unknown negative-risk status. In the first new pass, 73 remaining records matched the deadline retrieval shape but only three grouped anchors supplied two compatible cutoffs. A larger request budget alone could not create additional pairs from this frozen input. When the same snapshot was run again, the archive added zero duplicates.

The new event IDs were 1045555, 1560714 and 774075. The two business leads concern Stripe and Bloomberg IPOs. Stripe's terms refer to an attached pricing rulebook. Bloomberg's terms use IPO completion and a distinct acquisition exception. Each is pending its own proof. The remaining technology lead shares its named organization with older research. Three IDs and three exact anchors do not establish three statistically independent events. Pricing yield and earnings remain unknown. [Measured counts and selected market IDs](orbit-deadline-frontier-result-2026-12-25.json).

## Second recorded catalog

At 13:01:04 UTC the original collector was read through one SQLite snapshot. Its last complete scan finished at 12:59:24 UTC. The separate publication field was unavailable. The [follow-up plan and aggregate](orbit-deadline-frontier-followup-2026-12-25.json) bind 10,000 retained rules and 319 excluded event IDs, including the first-wave nominations, the earlier pilots and recorded quote history. The plan was frozen before replay. Both arms searched 281 in-scope market records with the same budget.

| Outcome | Existing | With deadline retrieval |
| --- | ---: | ---: |
| New leads by pass | 4 / 0 / 0 / 0 | 12 / 8 / 0 / 0 |
| Existing numeric-threshold leads retained | 4 | 4 |
| New deadline leads | 0 | 16 |
| Sectors observed among all leads | 2 | 4 |
| Proven directions, books and model calls | 0 / 0 / 0 | 0 / 0 / 0 |

The updated arm archived seven political, nine technology, three business and one energy event ID. The politics set includes potentially related judicial confirmation events. The technology set includes several SpaceX and Anthropic subjects also represented in older research. The energy lead compares the same CME active-month daily-high definition with different starting points. It needs original exchange coverage of the additional interval before a forward direction can qualify. The official CME continuous series tracks settlement prices. Its product page alone does not certify the required daily highs under the market's contract-roll rule. CME lists official high data in End of Market Summary files. This comparison did not acquire or establish complete coverage of that interval. Do not infer independence from event IDs or treat unverified directions as priceable. [CME continuous series](https://www.cmegroup.com/market-data/cme-group-continuous-price-series.html) · [CME End of Market Summary catalog](https://datamine.new.cmegroup.com/catalog?category=FE05).

The second set produced 20 incremental pending rows relative to the excluded first wave and pilots, with 16 additional deadline leads over the older algorithm. Its input came from a later real collector observation rather than extra passes over the first snapshot. The two windows still overlap in retained markets. This establishes observable rotation across two source times. It does not estimate long-run yield.

To repeat this second replay use the local follow-up catalog and plan in `local/orbit-live-workbench/Deadline-frontier-followup-20261225`. Run the same helper in both trees. The read-only extraction used the actual `discovery_pool` rule body and collector-recorded event IDs. Unknown rule evidence remains pending.

## Reproduction

Run on the archived source with its prior quote-history cutoff. Each run uses an isolated temporary database. The optional output holds a local copy and must be a new directory.

```sh
python scripts/replay_deadline_frontier.py local/heldout/catalog.json \
  docs/acceptance/orbit-deadline-frontier-plan-2026-12-25.json \
  --out local/orbit-live-workbench/Deadline-frontier-20261225
python -m unittest discover -s tests -p test_deadline_frontier.py -v
```

In an isolated checkout of baseline `14cc556`, use the same replay helper, plan, snapshot and a separate output path. The first two positive regressions fail on that baseline. The mismatched-rule and already-quoted controls already leave the archive empty. All four targeted tests and all 397 Python tests pass on the candidate.

In real Chrome on the local observer, the research coverage page opened the new candidate from the archived real rules. Both rule bodies were present, the lead was visibly pending and labeled as not having requested a book, and both IDs transferred to the Workbench. The existing threshold archive path also passed. Screenshots and the raw replay index remain local.

```sh
python -m polyarb --data-dir local/orbit-live-workbench/Deadline-frontier-20261225 serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8772 --workbench
python scripts/check_dashboard.py --url http://127.0.0.1:8772 \
  --frontier-archive --deadline-frontier
```

Four passes over the same snapshot establish finite backlog and replay idempotence. Evidence of ongoing independent discovery requires new public metadata at multiple times, case-specific proof and distinct economic drivers. Keep the live collector isolated and the business reviewer pending.
