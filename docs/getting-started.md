# Getting started with PILON

A customer asks for shoes with room for their toes. Your catalog has a `Width` attribute, but that does not describe the toe box. PILON compares customer requests with your catalog's attributes and values, finds possible gaps, and checks product sources to propose changes with evidence.

**Start with the bundled synthetic demo.** You need Git and Python 3.11+. You do not need your own data, an API key, an LLM service or Prefect. The demo makes no model calls and incurs no LLM charges.

Already completed the [README quickstart](../README.md#try-it-locally)? Go straight to [Inspect the demo](#inspect-the-demo). Bring your own data after that walkthrough.

## Route 1: Explore the offline demo

### Install and start

The current workflow is on **`codex/background-loop`**, which has not yet been merged into `main`. These commands install directly from that source checkout. Cloning and installing Python dependencies use the internet; running the demo afterward is offline.

**macOS / Linux**

```sh
git clone --branch codex/background-loop https://github.com/jhuret1/pilon.git
cd pilon
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m pilon start --demo
```

**Windows PowerShell**

```powershell
git clone --branch codex/background-loop https://github.com/jhuret1/pilon.git
cd pilon
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pilon start --demo
```

Use a Python 3.11+ installation for `python3` or `py -3`. If this branch is already checked out, skip the first two commands and open a terminal in its folder containing `pyproject.toml`. Run all commands on this page from that folder.

The `.venv` folder keeps PILON's dependencies in a separate Python environment. Calling its Python directly works without activation, including in PowerShell; no execution-policy change is needed.

The terminal should print:

```text
Get started: http://127.0.0.1:8473/start
PILON background cockpit: http://127.0.0.1:8473/
```

Keep this terminal running while you browse. Open the address yourself; starting the server does not open a browser window.

### Inspect the demo

1. Open [**127.0.0.1:8473/start**](http://127.0.0.1:8473/start). Scroll to **Recent local runs** and click the **completed** run. You should see the **Benchmark** workspace for `running-shoes`, marked **Demo data**.
2. Choose **Opportunities**, click **toe box**, then select **Source requests**. Look for “wide toe box running shoes”. This need is separate from the model's existing `Width` attribute. Close the detail panel when finished.
3. Click **Open Extract →** above the Benchmark report. In **Extract**, inspect `toe box`: **Pace 01** has the quotation `Toe box: wide`, **Peak 06** has conflicting values, and **Cloud 05** has no known toe-box value.
4. Use your browser's **Back** button to return to Benchmark, then click **View before / after →** above the report. In **Induct**, review the before/after model: it proposes adding `toe_box` with `standard`, `tapered` and `wide` values and evidence-backed product assignments. The publication status is **Not published**. The removable-insole and arch-support proposals have no supported assignments in this initial demo.

You have now followed a customer request through **Benchmark** (find the gap), **Extract** (check product evidence) and **Induct** (review the change). Local rules and synthetic fixtures demonstrate the workflow; they do not measure accuracy on your catalog.

Nothing is published. The demo stores its results in `runtime/background.sqlite`. Press **Ctrl+C** in the terminal to stop the server. To return later, rerun the same `start --demo` command; unchanged inputs reuse the saved demo job.

<details>
<summary>Optional: save an HTML report without keeping the server running</summary>

After installation, run one of these commands from the same project folder.

macOS / Linux:

```sh
.venv/bin/python -m pilon loop demo
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pilon loop demo
```

Open `runtime/background-loop.html` in your browser. The accompanying data is in `runtime/background-loop.json`. This local report makes no inference calls.

</details>

### If something does not start

- **Python or Git is not found:** install the missing tool and reopen your terminal. Check `python3 --version` on macOS/Linux or `py -3 --version` on Windows; Python must be 3.11 or newer.
- **`No module named pilon`:** run the install command above with the same `.venv` Python used to start PILON, from the folder containing `pyproject.toml`.
- **Port 8473 is already in use:** append `--port 8474` to the demo command and open [127.0.0.1:8474/start](http://127.0.0.1:8474/start). Use that port throughout the walkthrough.
- **The browser cannot connect:** keep the server terminal open and check it for an error. Use the exact local address it prints.

## Route 2: Use your own catalog and requests

This route uses a configured inference connection to interpret your own requests. Stop the demo server with **Ctrl+C**, then start the guide with a separate workspace.

macOS / Linux:

```sh
.venv/bin/python -m pilon start --db runtime/my-benchmark/jobs.sqlite
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pilon start --db runtime/my-benchmark/jobs.sqlite
```

Open **[/start](http://127.0.0.1:8473/start)**. An empty workspace shows **No local runs yet** until you execute a Benchmark. Keep this terminal running and use a second terminal in the same project folder for the commands below. The pages help prepare configuration and commands; you run those commands yourself.

### Prepare your own files

Save these three files in the project folder:

| File | Contents |
| --- | --- |
| `model.json` | Your **catalog model**: categories, stable attribute keys, definitions and full observed value lists. |
| `requests.jsonl` | Customer requests, one JSON object per line. CSV with the same field names as headers also works. |
| `pilon.config.json` | Your **inference model** connection: endpoint, model identifier and run limits. |

Start with a small set of representative requests. The supplied configurations allow up to **20 records** per run; larger inputs require an explicit scope or limit change. The complete catalog model must fit the configured context.

<details>
<summary>Copy a minimal catalog model and two requests</summary>

This synthetic `model.json` describes the catalog structure only:

```json
{
  "category": "running-shoes",
  "version": "example-v1",
  "synthetic": true,
  "assessment_scope": "schema_only",
  "observation_period": "unknown",
  "demand_unit": "sampled_queries",
  "categories": [],
  "facets": [
    {
      "key": "width",
      "label": "Width",
      "definition": "Overall shoe width, not space around the toes.",
      "values": ["standard", "wide"],
      "values_status": "observed_not_exhaustive"
    }
  ],
  "assignments": []
}
```

Save `requests.jsonl` without an enclosing array:

```jsonl
{"id":"request-1","category":"running-shoes","role":"demand","source":"synthetic_example","text":"wide running shoes","count":1}
{"id":"request-2","category":"running-shoes","role":"demand","source":"synthetic_example","text":"running shoes with a removable insole","count":1}
```

Replace the examples with your real data and remove the synthetic flag. Keep immutable record IDs and unchanged source text. The model and records must share the same `category`. An empty `categories` array means no product taxonomy was supplied.

Here each row is one sampled request. `schema_only` with an unknown observation period permits undated requests and no product assignments. Preserve the actual meaning of dates and event counts when using measured demand. This review alone cannot establish product availability or coverage. See the [source record guide](source-connectors.md) for broader feeds.

</details>

### Choose the inference connection

Download `pilon.config.json` from **[/connectors](http://127.0.0.1:8473/connectors)**, or copy and customize an [OpenRouter](../configs/openrouter.json), [OpenAI-compatible](../configs/openai-compatible.json) or [local Ollama](../configs/local-ollama.json) template. Save it in the project folder.

Set the endpoint and model for your setup. Hosted providers use an API key stored in the named environment variable; Ollama needs an already running local service and model. The **[model connector guide](model-connectors.md)** covers credentials, limits and resume.

### Preview, then run

macOS / Linux:

```sh
.venv/bin/python -m pilon benchmark run --model model.json --signals requests.jsonl --config pilon.config.json --output-dir runtime/my-benchmark --db runtime/my-benchmark/jobs.sqlite
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pilon benchmark run --model model.json --signals requests.jsonl --config pilon.config.json --output-dir runtime/my-benchmark --db runtime/my-benchmark/jobs.sqlite
```

This is a **dry run**: no API key, model request or Benchmark job. Check the record count, model size and estimated requests/cost. A preview does not test endpoint availability or credentials.

When ready, enable inference explicitly. This step uses your configured local model or hosted provider; a hosted provider may charge for it.

macOS / Linux:

```sh
.venv/bin/python -m pilon benchmark run --model model.json --signals requests.jsonl --config pilon.config.json --output-dir runtime/my-benchmark --db runtime/my-benchmark/jobs.sqlite --execute
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pilon benchmark run --model model.json --signals requests.jsonl --config pilon.config.json --output-dir runtime/my-benchmark --db runtime/my-benchmark/jobs.sqlite --execute
```

Execution sends the complete catalog model and each selected request record to your configured endpoint. For a hosted service, prepare inputs suitable for sending there. Configured prices drive estimates, not a guaranteed billing cap.

### Review in Benchmark

Return to [/start](http://127.0.0.1:8473/start), refresh, and open the completed run matching the printed job ID. The server and command above use the same database.

Review represented needs, proposed attributes or values, and unresolved requests. Exact quotation and model-reference checks keep the review traceable; they do not guarantee correct interpretation. **This command stops at Benchmark.**

## Follow one proposal into product evidence

Once a proposal is worth investigating, supply product sources from the same dataset and select its exact candidate key. **[Select proposals explicitly](tools-and-connectors.md#select-proposals-explicitly)** provides the commands and a source-record example.

**Extract** checks product evidence. **Induct** shows the proposed change. Publication is a separate local action; connecting a PIM or storefront requires your own integration.

For a larger offline example, follow the [Home Depot replay](home-depot-example.md). It reuses supplied reviews for 1,000 requests and local CSVs; it makes no new inference calls and is not an independent accuracy test.

## Optional developer integrations

The [Python SDK guide](sdk.md) covers custom extractors and durable local extraction. Its [optional integrations](sdk.md#optional-integrations) include Prefect orchestration. Neither extension packages nor Prefect are needed for the demo or the built-in local workspace.

Other guides may abbreviate commands as `pilon …` or `python …`. Keep using the virtual environment from this page: `.venv/bin/python -m pilon …` or `.venv/bin/python …` on macOS/Linux, and `.\.venv\Scripts\python.exe -m pilon …` or `.\.venv\Scripts\python.exe …` on Windows.
