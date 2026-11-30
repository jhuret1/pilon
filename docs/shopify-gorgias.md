# Customer questions → catalog changes

Import one category from Shopify and its Gorgias conversations. Benchmark compares
customer needs with the existing fields **and values**. Product sources are retained
separately for Extract. Neither this connector nor its setup page writes to a store.

![The local Shopify + Gorgias workspace](assets/shopify-gorgias.jpg)

## Try the entire walkthrough without accounts

From the installed repository:

```sh
pilon connect demo --db runtime/background.sqlite
pilon start --db runtime/background.sqlite
```

Open [Commerce sources](http://127.0.0.1:8473/commerce). The example runs both source
transformations, Benchmark, Extract and the Induct projection using fictional bags
and **supplied decisions**, with no API key or model calls. It is a workflow test,
not an accuracy result. It contains:

| Case | Expected result |
| --- | --- |
| English and French questions about 16-inch laptops | Reuse Laptop compatibility; investigate the missing value. |
| A follow-up repeating the same question | Count one conversation for that need. |
| Black color and 13-inch compatibility | Already covered; no duplicate filter proposal. |
| Weather resistance, an existing but empty field | Keep the field; investigate its missing value. |
| Attachment to a suitcase handle | Propose Luggage pass-through and retain its exact product evidence. |
| Comfortable for long walks | Retain the demand even without product evidence. |
| “Will it fit?” without an object | Needs clarification. |
| An agent-only ticket or internal note | Not a customer demand. |
| A bag with a 16-inch exterior height | Not proof of 16-inch laptop compatibility. |

Eight retained conversations produce four grouped proposals, two conversations
with represented requirements and one unresolved conversation. The projection adds
one attribute and extends one value domain, with two new product assignments. The
other proposals remain without supporting product evidence. Nothing is published.

![Customer messages are distinct from staff context](assets/commerce-conversation.jpg)

## Connect authorized accounts

1. Prepare `commerce.config.json` in the local `/commerce` page, or copy
   [the example](../configs/shopify-gorgias.example.json).
2. Select a Shopify product query and a Gorgias view for the **same declared category**.
   PILON does not infer this correspondence. Set an inclusive UTC observation window.
3. Put the credentials in the environment of the process running PILON:
   `SHOPIFY_ACCESS_TOKEN`, `GORGIAS_EMAIL`, `GORGIAS_API_KEY`. The config stores only
   these variable names. Shopify requires authorized `read_products` access; the
   Gorgias account needs ticket/message read access. This alpha uses existing API
   credentials; it does **not** implement app installation or OAuth.
4. Preview, then explicitly fetch:

```sh
pilon connect shopify-gorgias --config commerce.config.json
pilon connect shopify-gorgias --config commerce.config.json --fetch
```

The first command validates without reading credentials, writing files or making
network requests. `--fetch` reads the two configured accounts; it does not invoke
an inference provider. No real store has been used to certify this integration yet;
tests use documented response shapes and injected transports.

The import prints a content-addressed snapshot directory containing:

| File | Contents |
| --- | --- |
| `model.json` | Existing definitions, observed values, parent product assignments and separate variant information. |
| `demands.jsonl` | One record per conversation; customer-only text, message spans, separate contextual replies and source IDs. |
| `catalog.jsonl` | Parent-product sources for Extract, with stable IDs and exact source text. |
| `manifest.json` | Scope, counts, exclusions, completeness, versions and content hashes. |

Snapshot provenance must match the configured tenants, query, API version and view.
`latest.json` changes only after all files have been verified and the snapshot
directory committed. Failed requests leave the previous pointer intact. Identical
normalized content reuses a snapshot. `last-fetch.json` records fetch time and page/
request counters; those counters do not create a new content revision.
The API traversal itself is **not** a transaction across Shopify and Gorgias; a store
may change during pagination. Completeness means traversal of the selected source,
not an atomic global-store state or complete customer history.

## Interpret the conversations

Use the printed `model` and `demands` paths with the existing model connector:

```sh
pilon benchmark run --model MODEL_PATH --signals DEMANDS_PATH --config pilon.config.json --output-dir runtime/commerce-benchmark --db runtime/background.sqlite
```

This is another dry run. Add `--execute` only for actual inference using your
[model configuration](model-connectors.md). Default limits are 20 demand records
and 60,000 model characters: explicitly adjust them or select a smaller source
scope. No values are silently truncated. Do not load every category into one prompt.

Every definition, attribute, observed value and scope, plus each conversation and
its retained context, are sent to the chosen endpoint on execution. Product and
variant instances and their evidence stay in the local snapshot for Extract; they
are not repeated in every schema-review request. Contact redaction is best-effort,
not a guarantee of anonymization. Review the exported text before sending it to a
hosted provider. No raw customer object, email credential or API key is retained.

Choose proposals for the next stage using their exact candidate keys:

```sh
pilon loop enrich BENCHMARK_JOB --candidate CANDIDATE_KEY --signals CATALOG_PATH --db runtime/background.sqlite
pilon loop work --once --job ENRICHMENT_JOB --db runtime/background.sqlite
```

Structured Shopify fields carry source annotations. Free-form descriptions still
need supplied annotations or an extractor callback to qualify arbitrary statements;
the Benchmark provider is not an autonomous Extract adapter. The fictional demo
supplies those annotations explicitly. See [tools and connectors](tools-and-connectors.md).

## Boundaries that matter

- Customer quotations must fit inside one message span. Agent replies and prior
  customer turns can clarify context, but cannot become new demand or product truth.
  Changing context invalidates a previously attached semantic decision.
- A thread counts once per grouped need; this is **not unique shoppers**. Different
  needs in the same conversation may contribute to several proposals.
- Window selection uses customer-message dates, not just ticket creation dates.
  The ticket limit selects recently updated tickets in the chosen view. An older
  relevant conversation can fall outside that bound; the manifest exposes this.
- Known contact fields, common email/phone patterns, internal notes and marked
  automation are handled before persistence. Unmarked quoted history or sensitive
  prose can remain; redaction and automation detection are best-effort.
- Unused PRODUCT and PRODUCTVARIANT definitions are retained, so empty fields are
  not mistaken for absent ones. Unsupported metafield types stay explicit and are
  not converted to guessed values. Reference/metaobject values are not dereferenced.
- Parent products define the inventory denominator. Variant records and assignments
  stay separate; a single variant's property is never copied to every parent product.
  Variant-owned proposals remain visible in Benchmark but the current product-only
  Extract/Induct handoff rejects them until a variant-aware path is available.
- Cursor cycles, conflicting identities, invalid responses and safety bounds fail
  explicitly. HTTP 429/transient server failures get bounded retries. GraphQL errors,
  including throttling returned inside HTTP 200, abort this initial import safely;
  retry the import later. In-progress pages are not durable checkpoints yet.
- Shopify currently uses separate per-product/per-variant queries. It is suitable
  for an initial bounded category, not a bulk-catalog throughput claim. A bulk export
  path and incremental webhooks remain work for the hosted app.
- Storefront filter configuration is unknown. Writing a metafield, enabling a filter
  and verifying its display are different operations. All remain separate from this
  read-only source connector.

## API references

The adapters target Shopify Admin GraphQL `2026-10` and Gorgias REST. The source
configuration pins the Shopify version explicitly.

- [Shopify products](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/products)
- [Shopify metafield definitions](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/metafieldDefinitions)
- [Gorgias tickets](https://developers.gorgias.com/reference/list-tickets)
- [Gorgias messages](https://developers.gorgias.com/reference/list-messages)
- [Shopify Search & Discovery filters](https://help.shopify.com/en/manual/online-store/storefront-search/search-and-discovery-filters)

For the proposed installable product, see [Shopify app design](shopify-app.md).
