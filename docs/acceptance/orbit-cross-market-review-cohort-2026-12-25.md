# Orbit · Cross-market review cohort after S3

A read-only preflight rechecked ten saved cross-market directions. It joins the frozen catalog and earlier research plans to four H-series archives, thirteen retained Workbench histories, and both fixed single-market controls. The collected archives mapped 29 previously touched market IDs to 18 public event IDs, with zero unmapped IDs. A separate snapshot preserved the 296 event IDs in the collector's quote history. Workbench rules-only records do not count as quote requests. Actual book attempts count even if a provider returned no depth or the books failed pricing.

| Disposition | Count | Subjects |
| --- | ---: | --- |
| History clear within supplied sources. Ready to submit for independent rule review | 6 | Anduril IPO, Stripe IPO, 2027 federal funds upper bound, Rahul Gandhi qualifying arrest, OpenAI HLE, U.S. Senate judge confirmation |
| History clear within supplied sources. More rule evidence needed | 2 | Next Claude Sonnet Arena entry, UK second-chamber replacement |
| Same-market control already observed in the event family | 2 | U.S. Treasury daily yield, Artemis III launch |
| Eligible to start the independent cross-market pricing trial | 0 | Independent approval remains pending |

The Treasury cluster deliberately treats sibling rate thresholds and tenors as related for this shortlist. Artemis and Treasury keep their earlier single-market technical samples even if the exact cross-market direction still has no pricing record. Explicit related event IDs support conservative exclusion. Independence among remaining events remains subject to review. The archive inventory is scoped to the retained and explicitly supplied sources.

A four-study live Gamma recheck read the Anduril IPO, federal funds upper bound, Rahul Gandhi, and OpenAI HLE rules. The existing exact rule and clarification versions matched every retained candidate. The Anduril path also re-read the official rule attachment. All four remained pending independent review. The recheck made zero book and model requests. Chrome reopened the refreshed political study after reload and checked its correct Eastern time with no new market requests. Store the versions and timestamps with the review questions, then refresh the rules again at eventual pricing admission.

[Candidate references, version pins, and actual recheck results](orbit-cross-market-review-cohort-2026-12-25.json).

## Reproduce and continue

All five focused new regressions and the full 463-test suite passed. Three focused checks exposed the missing source-aware readiness path on baseline `6fd0141`. The screen now freezes the list of archive databases and rejects duplicate declared families. Both runs on the frozen histories gave byte-identical receipts.

```sh
python -m unittest discover -s tests -p test_orbit_holdout.py -v
# With local archived inputs and the same frozen roster:
python scripts/check_orbit_holdout.py "$orbit_catalog" "$orbit_catalog_digest" \
  --prior-plan docs/acceptance/orbit-v1-shadow-S1-plan.json \
  --review-roster "$orbit_roster" --workbench-root "$orbit_workbench" \
  --collector-snapshot "$orbit_collector_snapshot" \
  --prior-control "$orbit_s2" --prior-control "$orbit_s3" \
  ${orbit_archive_args[@]}
```

The local inputs and replay receipt are in `local/orbit-live-workbench/New-family-admission-20261225`. Use `roster-frozen-history.json` and the `frozen-workbench` directory. Include the prior reports and each matching metadata archive with repeated `--prior-report` and `--prior-metadata` arguments. The public record excludes raw histories and collector databases.

The highest-value next review targets are the different business, macroeconomic, political and benchmark cases. Bind each independent disposition to its exact current rules. Before any trial, recertify both markets and use a prospective one-check-per-slot design with the same freshness and pricing gates. Retain the complete denominator and never fill missing windows after the fact.
