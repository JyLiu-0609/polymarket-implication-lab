# Orbit Workbench · external rule evidence

The local-only Workbench verifies the linked offering rulebook for the two pinned Anduril markets. It checks current public market versions and complete clarification lookups first. It reads one fixed HTTPS document, without redirects or credentials, with a four-second transfer bound and a 96 KiB limit. A failed request or changed file requires a new review. History retains the exact local bytes. Reopening recomputes the digest, original market identities, cutoff logic and certificate before it displays the result.

The cutoff calculations use the market's original New York timezone and normal binary settlement. June 30 pricing plus publication by July 4 is contained by December 31 pricing plus publication by January 4. A qualifying August IPO makes December YES and June NO, so the reverse NO(December) plus YES(June) pays zero. The forward record has status needs review. The reverse is rejected under the pinned wording. Both return before requesting any order book. Collector proof rules and sizing requirements did not change. The pinned reviewer identifier refers to developer rule reasoning, separate from independent business acceptance.

The published summary includes the [live market page](https://polymarket.com/event/anduril-ipo-by) and the [complete official offering rules](https://polymarket-upload.s3.us-east-2.amazonaws.com/IPO+By+-+Rules.pdf). The retrieved rulebook was 62,418 bytes with SHA-256 `0090b94e63ecdc5d79b26fff983105a29b9d77e92c9e0071ca8fad06eaae056b`.

## Verification

| Path | Observed result |
| --- | --- |
| Base `7a7b1dd` | Four targeted regressions failed with the old generic no-proof reason. No book request. |
| Candidate offline | 7 document cases and all 393 Python tests passed. Covered changed document, changed market or identity, failed fetch, reversed rules, STOP and history tampering. |
| Real Chrome, current two public contracts | Searched by title, selected both contracts, verified the external document, displayed its original time zone and opened the saved result after reload. Result `141b3de3f174423b8be2613144688bf6` retained the rule-review gate and zero books. |
| Real Chrome, reverse | `f193afb41aff4b0baf87d41110b2ecec` retained rejection and zero books, then reopened after reload. Two earlier reverse attempts returned saved metadata failures, one with a TLS EOF, another with native curl errors 52 and 35. |
| Entrances | Ordinary and hosted HTTP smoke checks, offline dashboard Chrome flow and JS syntax passed. Separate original observer source remained read-only. |

This preview uses a small real retained catalog slice for search. The actual rule checks use fresh public endpoints. Screenshots and the archived PDF stay local. The fixture contains only the two original public rules needed to reproduce the test. The public PR does not contain the Workbench database.

Run from the study tree. An existing read-only collector store and an isolated output directory are required for the live route. Enter IDs directly if the observer's index does not contain both titles. Use optional `--workbench-catalog --market-search "Anduril IPO" "Anduril IPO"` when both titles are in the index.

```sh
python -m unittest discover -s tests -p test_workbench_documents.py -v
node --check polyarb/static/app.js
python -m polyarb --data-dir local/orbit-live-workbench/Anduril-preview serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8771 --workbench
python scripts/check_dashboard.py --url http://127.0.0.1:8771 \
  --workbench-pair 7818374 7818375 --workbench-document
```

Independent acceptance should recheck the exact attachment and both market hashes, verify the later deadline proof and the August counterexample, attempt a changed document and history, and verify zero book requests around the gating decision. A future change in the PDF or a contract requires a new evidence version. Review and the later prospective price-coverage experiment are open.
