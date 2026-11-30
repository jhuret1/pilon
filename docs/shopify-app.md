# PILON for Shopify — proposed product

**Status: product direction, not an installed or published Shopify app.**
The [local source connectors](shopify-gorgias.md) and fictional walkthrough exist.
Installation, hosted operations, merchant billing and downstream writes do not.

## Promise

**Turn customer questions into product knowledge.**

PILON helps a catalog or merchandising team answer: what do shoppers keep asking,
what is already represented, which product sources support an improvement, and what
information still needs to be obtained? The first deliverable is an inspectable
catalog action, not an ontology diagram or an unsupported conversion forecast.

Start with brands selling products with meaningful compatibility, material, use-case
or suitability distinctions, enough product questions and accessible source data.
Bags + laptop compatibility is an initial example. Low-volume shops may learn more
from a one-time diagnostic than from a recurring subscription.

## Format and integration

- A public-distribution embedded Shopify app with a hosted PILON worker/backend.
  Use Shopify-native components and authentication for its admin surface. Keep the
  open-source engine reusable outside Shopify.
- First merchant flow: install → authorize catalog read → connect Gorgias → choose
  category and history → see the first completed opportunities as work progresses.
- Gorgias is optional for trying an imported demand sample; it is required for the
  initial live conversation connector. Do not promise Shopify Inbox access.
- The merchant should not configure embeddings, prompts or API keys for a hosted
  standard plan. Bring-your-model settings remain an advanced/self-hosted option.
- Add a contextual product-admin block later: missing requested properties, supporting
  evidence and approved changes for this product. An admin extension can surface this
  alongside the product without replacing the Shopify catalog editor.
- Run analysis asynchronously. Version sources and decisions, enforce per-shop
  isolation, retry failed jobs, and recompute changed source content only.
- Publication: preview field definition/value/owner changes, request appropriate
  write permissions, use concurrent-write checks and retain an undo record. Filter
  activation needs its own supported workflow and verification.

Shopify supports [admin extensions](https://shopify.dev/docs/apps/build/admin).
Choose [public distribution](https://shopify.dev/docs/apps/launch/distribution)
for a multi-merchant product; custom distribution is limited in store scope and
cannot use Shopify app billing. The distribution choice cannot simply be switched
later, so use separate development and production app records deliberately.

## First screen: a short action list

Three primary views: **Opportunities**, **Product coverage**, **Changes**.
Connections and usage belong in settings. Keep technical provenance behind details.

An opportunity card, with illustrative figures clearly labelled in sales material:

> **Laptop compatibility: add 16-inch**
> Requested in 18 distinct conversations · Bags
> Existing field: Laptop compatibility
> 12 products supported · 8 need information
> **Review 12 proposed updates** · Inspect the requests

Clicking opens a wide review panel:

1. The customer wording and counted conversation IDs.
2. The existing field and values, then the exact proposed diff.
3. A product table: supported / contradicted / unknown, with source passages.
4. Apply the selected supported changes or request missing information.

Counts always include the relevant denominator and time window. A schema match is
not product coverage. The 18/12/8 figures above are a UI illustration, not measured
PILON results. Ranking initially uses observed distinct conversations and verified
coverage; no invented lost-sales or revenue-potential number.

The install page and first App Store screenshot should show this before/after.
A short walkthrough follows one real request to one reviewable field update. Keep
proof access free: confidence should come from inspectability, not a paywall.

## Pricing hypothesis

Test willingness to pay before committing to public prices. Proposed USD monthly
plans, per store, with a visible allowance and no surprise overages:

| Offer | Hypothesis | Included scope |
| --- | --- | --- |
| First diagnostic | Free, once | One category, up to 100 conversations and a bounded catalog; full evidence for the surfaced opportunities. |
| Starter | $79/month | Up to 1,000 new/updated conversations per month and 1,000 parent products; weekly analysis, evidence and reviewed changes. |
| Growth | $249/month | Up to 5,000 new/updated conversations per month and 10,000 parent products; daily updates, team review and history. |
| Larger stores | Quoted after measurement | Higher volume, more sources, governance and explicit service commitments. |

One conversation counts once within a billing period even if several messages or
needs are processed. Replays of unchanged inputs should not be charged again.
Track processing work separately to budget pathological long threads, large variant
catalogs and extraction-heavy sources. Define a fair-use limit and a clear pause or
approved upgrade before launch. Seat count and tokens should not be the main value unit.

Launch with the free diagnostic and one paid plan, then introduce Growth after demand
and support costs justify it. For early design partners, test actual $79 payments;
a positive interview is not a willingness-to-pay result. Recurring value must come
from newly detected needs and maintained coverage, not repeatedly selling the same report.

Hosted inference, storage, source sync and support must be included in unit economics.
Measure model + infrastructure + support cost per store and eligible conversation,
as well as opportunity acceptance, evidence correctness, retained usage and paid
conversion. Avoid claiming a sales uplift until a controlled evaluation supports it.

[Shopify App Pricing](https://shopify.dev/docs/apps/launch/billing) is the default
for new public apps and supports plans, usage-based pricing and trials. The local
repository does not create subscriptions or charge merchants.

## Release sequence

1. Finish the read-only connector walkthrough and its source/evidence tests.
2. Evaluate actual merchant conversations on an authorized bounded category.
3. Build the embedded install/auth surface and hosted per-shop queue.
4. Connect Gorgias with merchant authorization and enforce retention/deletion.
5. Add the product extraction adapter and compare judgments with independent review.
6. Ship explicit Shopify writeback with preview, provenance, concurrent-write checks
   and rollback; keep filter activation separate.
7. Measure first-diagnostic activation and operating cost with a few design partners.
8. Complete billing, install/uninstall/data-handling flows and App Store review.

The local engine is a useful foundation; the multi-tenant product is a distinct
delivery milestone. Public listing and real-store writes require their own verified
configuration and acceptance checks.
