# Isolated Extract and Induct on public development data

The native lexical parser recovered **45 of 264** expected SKU assignments from 21 known candidates. Every candidate received all 28 family source records. Two additional predictions had exact manufacturer quotations and contradictory supplier evidence. Induct accepted both. With oracle product evidence, Induct added all 264 expected assignments, but six requested derived filters became ordinary facets.

## Extract

Precision and recall below use the common scorer on distinct family, product, key and value assignments. A true positive also needs a verified source span containing an allowed proof. All 45 true positives also matched the exact oracle bounds. The measured parser recovered 29 of 60 missing-value assignments, 16 of 108 missing-attribute assignments and zero of 96 derivable assignments.

| Domain | Expected | Predicted | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DIY | 80 | 6 | 6 | 0 | 74 | 1.000 | .075 | .140 |
| Fashion | 94 | 30 | 28 | 2 | 66 | .933 | .298 | .452 |
| Maison | 90 | 11 | 11 | 0 | 79 | 1.000 | .122 | .218 |
| **Pooled** | **264** | **47** | **45** | **2** | **219** | **.957** | **.170** | **.289** |

Both errors concern fashion products. The manufacturer for SKU `117f26d246dd5183` identifies hook-and-loop cuffs, while its supplier says the cuffs use press studs. SKU `21b3d6f01d440ece` has a labeled cross-back entry and a supplier description of a racerback. The parser recognized the labeled entries and missed both opposing prose claims.

## Induct

Each row scores the actual schema and SKU changes from a fresh call to native `build_projection`. A new facet counts as a missing-attribute output. An existing facet gaining a value counts as a missing-value output. The schema diff has no representation for a derived rule. We associate each diff with the family in its isolated input. The six oracle-supported derived filters yielded six ordinary facet additions, which count as both a missed derivable opportunity and an unexpected missing-attribute opportunity each.

| Domain | Extract input | Opportunity TP / FP / FN | Opportunity precision / recall / F1 | SKU TP / FP / FN | SKU F1 |
|---|---|---:|---:|---:|---:|
| DIY | Oracle | 4 / 2 / 2 | .667 / .667 / .667 | 80 / 0 / 0 | 1.000 |
| DIY | Parser | 2 / 0 / 4 | 1.000 / .333 / .500 | 6 / 0 / 74 | .140 |
| Fashion | Oracle | 6 / 2 / 2 | .750 / .750 / .750 | 94 / 0 / 0 | 1.000 |
| Fashion | Parser | 6 / 0 / 2 | 1.000 / .750 / .857 | 28 / 2 / 66 | .452 |
| Maison | Oracle | 5 / 2 / 2 | .714 / .714 / .714 | 90 / 0 / 0 | 1.000 |
| Maison | Parser | 3 / 0 / 4 | 1.000 / .429 / .600 | 11 / 0 / 79 | .218 |
| **Pooled** | **Oracle** | **15 / 6 / 6** | **.714 / .714 / .714** | **264 / 0 / 0** | **1.000** |
| **Pooled** | **Parser** | **11 / 0 / 10** | **1.000 / .524 / .688** | **45 / 2 / 219** | **.289** |

Both arms emitted 11 identical typed opportunities and 45 identical cited SKU assignments. The oracle-input arm alone emitted ten schema changes, including the six mistyped derivations, and 219 SKU assignments. The parser-input arm alone emitted the two disputed SKU assignments.

| Induct input | Blocked unknown candidate/SKU pairs | Blocked conflicting candidate/SKU pairs | Distinct conflicting SKU facts | Candidates blocked for no evidence |
|---|---:|---:|---:|---:|
| Oracle | 27 | 27 | 24 | 0 |
| Parser | 312 | 0 | 0 | 10 |

Different requested values can target the same SKU and key, accounting for the difference between 27 conflict blocks and 24 distinct SKU facts. Filtering happens after native conflict resolution. A candidate for a missing value retains conflicts on its key and accepts only assignments for the requested value.

## Inputs and replay

The study takes actionable candidate identities from the public development opportunity oracle, visible labels and aliases from its schema, and all same-family product text. Across DIY, fashion and maison, six families supply 168 catalog records and 588 candidate–record exposures per arm. Each extraction and projection receives a fresh deserialization of the original candidate, model and source records. The oracle extraction callback supplies quoted development facts for the candidate key. Native Extract checks the source, product, offsets and quote, groups competing values by product and passes the evidence to native Induct.

The accepted-fact inventory omits conflicting claims. For the oracle arm, exact same-family lines carrying a unique labeled key and value elsewhere in the development inventory identify opposing proofs in the supplied records. Two additional supplier sentences appear only on disputed products. “Two spare covers accompany the first sleeve.” supplies the multipack value, and “La fonte intérieure porte une couche d’émail.” supplies the enameled cast-iron value. The oracle uses these supplementary readings only when two distinct values have source evidence and the accepted-fact inventory has no assignment. The parser receives the original source text alone.

`summary.json` includes the domain and pooled scores, data and implementation digests, candidate snapshots by hash, source IDs, quoted assignment evidence, conflict evidence, blocked proposals and schema changes. The common scorer uses one deterministic proof per predicted SKU fact. The audit retains all supplied proofs. These are isolated stage measurements on synthetic development cases with oracle candidates. Direct JSON and LangExtract live extraction remain unmeasured pending the keyed baseline HTTP run. This study made zero model or network calls.

From the repository root in PowerShell, run either command after setting the source path.

```powershell
$env:PYTHONPATH = "src"
python -m experiments.stage_study --check
python -m experiments.stage_study --output runtime/stages-reproduction/summary.json
```
