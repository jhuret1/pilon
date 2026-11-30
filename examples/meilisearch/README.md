# Read an existing Meilisearch index

**No index yet? [Run the disposable Docker example](../../docs/adapter-quickstart.md#3-try-a-real-meilisearch-index)**
to inspect four fictional products and a local HTML report, without a model key.

This adapter only sends GET requests. It does not create indexes, import products,
change settings, activate storefront filters, or publish a canonical ontology.

Install PILON in your environment, edit `source.json` for an existing index, and
set `MEILISEARCH_API_KEY` in your environment. Use a key scoped to that index with
`indexes.get`, `settings.get`, and `documents.get` access. Omit `api_key_env` for
an unauthenticated local server. Never place the key directly in the config or URL.

From the repository root:

```console
python examples/meilisearch/read_snapshot.py examples/meilisearch/source.json --output runtime/meilisearch/snapshot.json
```

The output must be a new local filename. Reading requires an explicit command;
`validate_config(config)` alone does no network or environment access.

The shared benchmark example uses `configs/benchmark-meilisearch.json` and the
included `queries.csv` (`id,query`, Tools requests). After adapting that config's
source and inference settings:

```console
pilon benchmark index --config configs/benchmark-meilisearch.json
pilon benchmark index --config configs/benchmark-meilisearch.json --fetch
pilon benchmark index --config configs/benchmark-meilisearch.json --execute
```

The first command previews offline, the second freezes the source locally, and
the third permits inference against that saved snapshot. The query CSV is an
illustrative fixture, not measured customer demand. Use your actual queries for
a real assessment. A source snapshot's `synthetic=false` describes its supplied
index observations; it cannot establish the authenticity of upstream content.

## Python interface

```python
from pilon.adapters.meilisearch import validate_config, read_meilisearch

config = validate_config({
    "kind": "meilisearch",
    "url": "http://127.0.0.1:7700",
    "index": "tools",
    "category": "Tools",
    "max_documents": 1000,
    "fields": ["brand", "power", "voltage", "specifications", "variants"],
    "text_fields": ["description", "details.summary"],
    # Optional: scope observations by one nonempty string category per document.
    # "category_field": "product_type",
})
snapshot = read_meilisearch(config)
assert snapshot["schema_version"] == 1
model, records, manifest = (snapshot[k] for k in ("model", "records", "manifest"))
```

For tests, inject `transport(request, timeout) -> (status, bytes)`; `request` is a
stdlib `urllib.request.Request`. A custom transport is trusted to honor the
timeout and network restrictions. The built-in transport disables redirects and
proxies, uses HTTPS except for localhost/literal loopback, and accepts an origin
URL only (no path, query, fragment, or URL credentials). Failures raise the safe
`MeilisearchError(ValueError)` without response bodies or authorization headers.

Defaults are 1,000 documents, 100 per page, and a 10-second timeout. Hard ceilings
are 10,000 documents, 1,000 per page, 1,005 requests, 8 MB per response, and 64 MB
total response bytes. Timeout is at most 60 seconds. JSON nesting, node count,
and observed field count are also bounded; exceeding any bound fails closed.

## Reading the snapshot

- `model` is the legacy benchmark shape: string-valued facets, schema-only
  assessment, unknown observation period, and `sampled_queries` demand unit.
  `source_scope` carries scan and visibility limits into inference. Every facet
  also carries `typed_observed_values` and `typed_values_by_scope`; integer `1`,
  float `1.0`, boolean `true`, and string `"1"` retain their types. Blank strings
  and typed scalars are preserved, but are not coerced into legacy `values`.
  A numeric/bool observation is not a valid string `matched_value` unless that
  string actually occurs in `values`.
- `records` contains one catalog record per requested string text field and
  document, including empty strings. Original Unicode, HTML, spacing, and line
  endings survive exactly. Null/missing/nonstring text fields produce no text
  record and are counted. There are no synthesized quotations or assignments.
- `manifest.documents` retains selected typed metadata and source identities.
  Document identities are qualified by source/index; the adapter does not infer
  shared product identity across documents or create variants.
- `manifest.coverage` counts sampled documents and null/missing/empty values,
  exposes omitted observed fields, and always leaves schema completeness false.
  A missing value means absent at the returned object path, including a missing
  or nonobject ancestor; it does not prove a real product lacks that property.
- `manifest.settings` keeps an allowlist of search configuration fields. It is
  independent of observed product fields. Embedder credentials and URLs are not
  exported. Storefront filter availability remains unknown.
- `manifest.consistency` records metadata/settings/count checks before and
  after scanning. A detected change, duplicate/missing ID, malformed page, or
  incomplete page fails without returning a snapshot. Unchanged checks do not
  establish an atomic snapshot; concurrent changes can evade those checks.
- `manifest.fingerprint` hashes canonical source observations and effective
  config, excluding the authentication environment variable name/key. It is
  deterministic for the same observations and scan configuration.

`fields` selects metadata locally after full documents are fetched, preserving
nested ownership. Omit it to inspect all returned fields; `[]` selects none.
Text and category fields are independent of metadata selection. Selectors are
dotted object paths; selecting an object includes its observed descendants.
Arrays are kept intact, so `variants.color` does not traverse a variants array.
Scalar arrays can contribute observed domains, but object/mixed nested arrays
never become cross-variant product facts. Snapshot JSON pointers distinguish
literal dots/slashes in source keys from nested paths. Literal dotted keys are
observable with omitted `fields`; dotted selectors always mean nested paths.

When `category_field` is provided, only single nonblank string categories scope
facets. Missing/null/array/object categories remain visible in metadata and
coverage, but their values are excluded from model facets. Without that field,
`category` is a user-supplied scope label for the whole index, not an inferred
taxonomy. Domains from a bounded offset prefix are observations, not exhaustive
allowed values or a representative random sample. Vector retrieval is disabled.

## Local HTTP acceptance

```console
python -m pytest tests/adapters/test_meilisearch.py -q
```

The suite includes a temporary loopback HTTP server, so no external account or
running Meilisearch instance is required. Its real urllib test exercises paged
reads, proxy bypass, and redirect refusal. The other tests use injected transport.

Protocol references verified against the primary documentation:
[get index](https://www.meilisearch.com/docs/reference/api/indexes/get-index),
[list settings](https://www.meilisearch.com/docs/reference/api/settings/list-all-settings),
and [GET documents](https://www.meilisearch.com/docs/reference/api/documents/list-documents-with-get).
The latter supports `offset`, `limit` (including zero for the final count check),
and `results`/`total`; its documentation marks GET listing for future deprecation.
This adapter intentionally retains the agreed GET-only contract.
