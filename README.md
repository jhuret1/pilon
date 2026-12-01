![PILON — Your catalog has blind spots.](docs/assets/pilon-hero.svg)

**Turn customer demand into a schema diff. Keep the evidence.**

Customers ask for things your catalog cannot yet describe: shoes with room for their toes, or a product that kills gnats rather than repels them. PILON helps catalog and search teams find those gaps. It compares search and support requests with your existing attributes **and their values**, checks product evidence, and proposes changes you can review with their source quotations.

[**Try the demo**](#try-it-locally) · [**See the evidence**](docs/home-depot-example.md) · [**Bring your data**](docs/getting-started.md#prepare-your-own-files) · [**Contribute**](CONTRIBUTING.md)

## “gnat killer” is two requirements

In the recorded Home Depot example, the request asks for a target pest **and** an action. The catalog already has `Pest Type`; the missing pieces are more precise:

| Attribute | Existing model | Proposed change |
| --- | --- | --- |
| `Pest Type` | Present, but no observed `Gnats` value | Reuse the attribute; add `Gnats` |
| `Pest control action` | Absent | Add a separate attribute: `kill`, `repel`, `trap` |

Reviewed descriptions support **4 kill, 6 repel and 2 trap** assignments. Keeping the action separate preserves the distinction between a killer, a repellent and a trap. Each assignment links to its source evidence and scope.

[Inspect the recorded example →](docs/home-depot-example.md)

![The actual Induct workspace: Pest Type gains Gnats, and a separate Pest control action attribute holds kill, repel and trap.](docs/assets/home-depot-induct.jpg)

*Recorded Home Depot run · proposed changes in the Induct workspace · not published. The quickstart below uses a separate, bundled synthetic shoe example.*

## Try it locally

You need **Git and Python 3.11+**. Start with the bundled demo: no data preparation, API key, model service or Prefect setup. **No model calls or LLM charges.**

Install from the `main` source checkout. Cloning and installing dependencies need internet access; the demo itself runs offline.

**macOS / Linux**

```sh
git clone https://github.com/jhuret1/pilon.git
cd pilon
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m pilon start --demo
```

**Windows PowerShell**

```powershell
git clone https://github.com/jhuret1/pilon.git
cd pilon
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pilon start --demo
```

These commands use the virtual environment directly; no activation or PowerShell execution-policy change is needed. Already have the repository checked out? Start at the virtual-environment command in the folder containing `pyproject.toml`.

1. Open [**127.0.0.1:8473/start**](http://127.0.0.1:8473/start) yourself and scroll to **Recent local runs**. Open the **completed** run.
2. In **Benchmark**, choose **Opportunities**, open **toe box**, then **Source requests**. You should see customer wording behind the missing attribute, separate from the existing `Width` attribute.
3. Close the detail panel and click **Open Extract →** above the Benchmark report to inspect product evidence. Return to Benchmark and click **View before / after →** to review the proposed model. The [short walkthrough](docs/getting-started.md#inspect-the-demo) explains what to look for.

Keep the terminal running while you browse; press **Ctrl+C** to stop. The demo saves its work locally under `runtime/` and publishes nothing.

[First-run guide and troubleshooting →](docs/getting-started.md) · [Use your own data later →](docs/getting-started.md#prepare-your-own-files)

## Three tools. Three separate decisions.

1. **Benchmark — Find what the model covers.** Compare demand with the full supplied model and observed values. Reuse covered attributes and values; surface missing ones and requests that need clarification.
2. **Extract — Check the product evidence.** Select proposals and supply product sources. Inspect exact quotations, proposed assignments, conflicts and unknowns.
3. **Induct — Review the change.** Inspect the before/after model, evidence-linked assignments and blocked proposals.

For your own data, the Benchmark command stops at its review. You choose what moves to Extract. The synthetic demo prepares all three stages so you can explore them. **Nothing is published automatically**; local publication is explicit, and connecting changes to your PIM or search index is a separate integration.

## A recorded run, with evidence to inspect

**1,000 distinct Home Depot queries** compared with **5,388 attributes and 122,088 observed attribute/value pairs**.

- **Benchmark:** 1,420 represented criteria, 43 value gaps, 9 attribute gaps and 562 unresolved criteria.
- **Extract:** 39 shortlisted descriptions reviewed; 22 products with supporting evidence.
- **Induct:** 3 new attributes, 1 value-domain extension and 34 evidence-linked assignments proposed. Two proposals remained blocked.

These counts replay **supplied agent reviews**, including a targeted second pass on 102 queries. They are **not independent accuracy results or measurements of the model connectors**. One query can contain several criteria; retrieval recall was not measured.

[Results manifest →](docs/examples/home-depot-results.json) · [Reproduce with your local source CSVs →](docs/home-depot-example.md#reproduce-benchmark-and-replay-the-reviews)

## Plug into your existing stack

**Already using Meilisearch or LangChain?** [Clone and test the adapters](docs/adapter-quickstart.md) with no API key, then plug in your own inputs.

| Existing stack | PILON integration | First result |
| --- | --- | --- |
| Meilisearch index + customer queries | Read-only snapshot of fields, typed values and index settings | Covered requests, proposed additions and unresolved cases in HTML/CSV/JSON |
| LangChain documents + your chat model | Optional model and document adapters | The same grounded decisions, budgets and resumable checkpoints |

[Integration quickstarts →](docs/integrations.md) · [Repository architecture →](docs/architecture.md)

Both stop at Benchmark. Index writes and publication remain separate. Offline
examples use synthetic data; they demonstrate integration, not model accuracy.

## Build on it

The [experimental study](experiments/README.md) includes a frozen multilingual development corpus,
a separately held test set, reproducible scoring and an offline comparison of evidence retrieval.
The [first development report](experiments/results/b0-dev/report.md) measures the rules baseline.

- [**Bring your own data**](docs/getting-started.md#prepare-your-own-files) — prepare a catalog model and requests, then preview a Benchmark before enabling inference.
- [**Shopify + Gorgias**](docs/shopify-gorgias.md) — a separate offline commerce demo and read-only account connectors.
- [**Python SDK**](docs/sdk.md) — typed evidence contracts, separately installed extensions and durable local extraction.
- [**Optional Prefect integration**](docs/sdk.md#optional-integrations) — orchestration for developers after the local workflow; unnecessary for the quickstart.
- [**Compatibility and dependencies**](docs/compatibility.md) — contract versions, optional integrations and upgrade checks.
- [**Getting started**](docs/getting-started.md) — demo, input formats and your first run.
- [**Model connectors**](docs/model-connectors.md) — providers, credentials, execution limits and resume.
- [**Tools and connectors**](docs/tools-and-connectors.md) — built-in capabilities, extension points and planned integrations.
- [**Source records**](docs/source-connectors.md) · [**Job lifecycle and publication**](docs/background-loop-contract.md).
- [**Contributing**](CONTRIBUTING.md) · [**Data handling**](SECURITY.md) · [**MIT license**](LICENSE).

**Local alpha · Python 3.11+ · MIT**
