# Development evidence retrieval at five records per candidate

Hybrid retrieval found 73 of 264 oracle-positive records across 21 development candidates. E5 alone found 63 and lexical retrieval found 39. Hybrid reached at least one positive record for 20 candidates, compared with 11 for lexical. Lexical returned fewer records and had slightly higher precision among the records it returned (39/55, 70.9%) than hybrid (73/105, 69.5%).

## Results

Each query had 28 eligible records from a single product family. P@5 uses five slots per query even if the lexical method returns fewer. Recall is averaged over positive queries. Micro recall pools positive query–record pairs. Hit queries counts candidates with at least one relevant result. The maximum possible average recall at five on this oracle is 49.6%.

| Domain | Method | Hit queries | Hits / positives | Returned | P@5 | Recall@5 | Micro recall@5 | MRR@5 | nDCG@5 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DIY | Lexical | 2/6 | 6/80 | 10 | .200 | .167 | .075 | .333 | .241 |
| DIY | E5 | 6/6 | 19/80 | 30 | .633 | .294 | .238 | .639 | .588 |
| DIY | Hybrid | 6/6 | 20/80 | 30 | .667 | .322 | .250 | .806 | .681 |
| Fashion | Lexical | 6/8 | 21/94 | 30 | .525 | .309 | .223 | .688 | .559 |
| Fashion | E5 | 8/8 | 28/94 | 40 | .700 | .335 | .298 | .594 | .622 |
| Fashion | Hybrid | 8/8 | 32/94 | 40 | .800 | .427 | .340 | .917 | .819 |
| Maison | Lexical | 3/7 | 12/90 | 15 | .343 | .232 | .133 | .429 | .370 |
| Maison | E5 | 6/7 | 16/90 | 35 | .457 | .211 | .178 | .607 | .439 |
| Maison | Hybrid | 6/7 | 21/90 | 35 | .600 | .308 | .233 | .607 | .574 |
| **Pooled** | **Lexical** | **11/21** | **39/264** | **55** | **.371** | **.243** | **.148** | **.500** | **.405** |
| **Pooled** | **E5** | **20/21** | **63/264** | **105** | **.600** | **.282** | **.239** | **.611** | **.551** |
| **Pooled** | **Hybrid** | **20/21** | **73/264** | **105** | **.695** | **.357** | **.277** | **.782** | **.698** |

| Candidate kind | Candidates | Positive records | Lexical hits | E5 hits | Hybrid hits |
|---|---:|---:|---:|---:|---:|
| Missing value | 9 | 60 | 31 | 24 | 35 |
| Missing attribute | 6 | 108 | 8 | 22 | 21 |
| Derivable | 6 | 96 | 0 | 17 | 17 |

E5 recovered passages for derivable candidates that lexical retrieval missed. For missing values, lexical retrieval recovered seven more passages than E5 alone. The oven-temperature candidate in the French cookware family was the single hybrid query with zero hits.

## What was measured

The public, synthetic development split contains 120 SKUs and 168 source records across six families. Each arm received the same 21 expected schema opportunities. The candidate query used the canonical key and the public catalog facet label, falling back to the key with underscores changed to spaces. A missing-value candidate also supplied the requested canonical value as a searchable phrase. The family and domain constrained the document pool. Demand text, oracle proof quotes and accepted assignment values for attribute-level opportunities were unavailable to the ranker.

Lexical retrieval used PILON's whole-phrase matches over visible text and could leave slots empty. E5 used cosine similarity of normalized, attention-mask mean-pooled vectors with its query and passage prefixes. Hybrid used equal-weight reciprocal-rank fusion with rank constant 60. All three used source IDs to break ties and the same cutoff of five. These settings were fixed before measurement.

Positive relevance required a same-family, same-key catalog fact with an exact source span. Missing-value opportunities also required an exact value match. The union of accepted proofs matched the public expected assignments. Across 588 eligible query–record pairs, 264 had a positive proof, 102 had an accepted fact for another value, and 222 lacked an accepted fact for the key. The latter group includes unknown and conflicting evidence. These records stayed eligible and earned zero relevance credit. The public oracle does not separately label every such pair as an omission or a conflict. The 48 secondary supplier records were available throughout.

The experiment isolates ranking after an oracle supplies the candidate. It measures neither candidate discovery nor the correctness of a downstream extracted claim. These 21 development queries share six families, so their results cannot establish performance on independent families. The sealed evaluation split was closed throughout.

## Compute and replay

The model was the local `intfloat/multilingual-e5-small` snapshot at revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, with SHA-256 `ce5aea491fdcec8d2775f0232959cb25017a5dcdb298c37f044b35d0f6fb5369`. The loader hashed the sorted relative names and binary file digests, used safetensors, and performed inference on CPU with two intra-op threads. Python was 3.13.3, PyTorch 2.11.0+cpu and Transformers 5.1.0. API spend was $0.

| Measured stage, all domains | Wall seconds | Process CPU seconds |
|---|---:|---:|
| Verify snapshot and load encoder | 27.144 | 22.938 |
| Build and persist passage indexes, cache initially absent | 6.809 | 13.219 |
| Read and verify the same indexes from disk | .173 | .250 |
| Lexical first ranking pass | .017 | .031 |
| E5 first ranking pass, including 21 new query vectors | .816 | 1.594 |
| Hybrid first ranking pass, reusing those vectors | .141 | .281 |
| Lexical repeated ranking pass | .018 | .031 |
| E5 repeated ranking pass, query vectors cached | .169 | .313 |
| Hybrid repeated ranking pass, query vectors cached | .161 | .328 |

All repeated passes reproduced the exact ordering and scores. The disk round trip reproduced the passage vectors. Timings are from one CPU run. First-pass timings reflect the execution order and shared vector index. CPU time is the process total across threads. OS file-cache temperature was uncontrolled.

`rankings.jsonl` contains each candidate, its eligibility and relevance sets, and the ranked IDs and scores. `summary.json` contains the exact input hashes, positive-set and raw-ranking hashes, full metrics and per-domain timings. The scoring replay rebuilds the public oracle, verifies the hashes, and recomputes every reported metric with no model load.

From the repository root in PowerShell, replay the published rankings or rerun inference with the frozen model installed. The second command writes new measurements to a separate directory.

```powershell
$env:PYTHONPATH = "src"
python -m experiments.retrieval_study --replay
python -m experiments.retrieval_study --output runtime/retrieval-reproduction --cache-dir runtime/retrieval-reproduction-cache
```

For a model at another local path, pass `--model-path PATH`. The same snapshot digest is required. The evaluator configures offline model loading and both OMP and MKL thread counts internally.
