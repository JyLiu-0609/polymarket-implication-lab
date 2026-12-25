# Orbit · Cross-event rule-clause discovery · 2026-12-26 Taipei

This offline experiment tests whether explicit affirmative clauses surface review candidates whose titles have no meaningful words in common. It does not test AI discovery or establish the profitability of any relation.

## Inputs and matched budget

The preregistered public catalog snapshot had 21,335 records at 14:06:01 UTC on December 25. Both arms used the original eligibility settings, retention limits and prior event exclusions. Of 1,875 markets admitted, 1,733 had a recognized affirmative clause and 1,567 had no recognized title category. The off-topic exclusion applies only to recognized sports and crypto categories. It does not classify the unlabelled remainder.

The control uses the existing catalog title/time and exact-rule retrieval. The alternative searches bounded, literal fragments of explicit affirmative clauses for title-disjoint pairs. In both arms each selected pair has different public event IDs, a bounded end-date gap and one placement per event ID. An event ID separates the research queue and cannot establish independence. Both arms received 12 placements.

| Result | Catalog title/time and exact rules | Outcome clause |
| --- | ---: | ---: |
| Pairs archived | 12 | 12 |
| Pairs without shared title terms under the experiment's tokenizer | 0 | 12 |
| Distinct public event IDs | 24 | 24 |
| Directional checks needing review | 24/24 | 24/24 |
| Automatically proved directions | 0 | 0 |

The 8,506 control retrieval records are directional and the 1,615 raw clause leads are unordered. The matched placement budget is the denominator for the comparison. Developer triage only covered the three named pairs below. This cannot establish the precision of either arm. See the [plan, full placement evidence and saved rule checks](orbit-rule-clause-bridges-2026-12-26.json).

## What the rules showed

- **Italian election.** Both contracts use the same election. Futuro Nazionale's vote share and PD's formal coalition with M5S can vary separately. The archived study has a hypothetical zero-dollar basket for each direction under normal binary settlement.
- **Two shipping straits.** IMF PortWatch supplies both markets. A seven-day moving average at Hormuz and zero traffic on a single day at Bab el-Mandeb can vary separately. Both hypothetical directions pay zero. This finding is based on the frozen archive. A current-rule fetch was not attempted for this pair.
- **Ukrainian referendum.** A lawfully announced referendum date followed by a majority against the proposal makes NO(scheduled) + YES(passed) pay zero. The forward direction requires more evidence of the accepted public scheduling process and observation start. This was a control-arm lead.

Chrome opened the cross-event archive, searched by the Italian market ID, verified both original rules and both counterexamples, and brought the pair into Workbench. Two current rule-only checks then read four complete rules and their official clarifications for the Italy and referendum cases. All four exact rule hashes matched the frozen inputs. A total of four Gamma requests succeeded and no book was requested. Both studies reopened after reload and remained outside price admission.

## Reproduce and continue

```sh
python3 scripts/compare_rule_bridges.py "$catalog" "$plan" --developer-triage "$triage" --preview "$new_preview"
python3 -m polyarb --data-dir "$new_preview" serve --port 8787 --read-only --workbench --observe-dir "$collector"
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8787 --clause-bridge-case 94d50ca0ca0cbc09c3b3ffdd2de1c6f9b1e0c0db5c75a1f858a2908ea500d14a 2483766 7975709
python3 -m unittest discover -s tests -p test_clause_bridges.py -v
```

Two equal-budget runs produced the same selected pairs. All 491 local tests and the clean wheel checks passed. The receipt records the effective eligibility configuration digest and excludes raw private databases and the full catalog. Every proposed direction remains unproved for pricing. Keep this method exploratory. The next discovery comparison should check whether the actor, target and action in each operative clause represent the same underlying occurrence before spending review budget on a pair. Keep the admitted cross-market pricing trial separately blocked until the original independent rule approval is available.
