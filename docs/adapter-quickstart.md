# Try the adapters from a fresh clone

Two small examples, with no API key or inference bill:

| Example | What you will see | Extra requirement |
| --- | --- | --- |
| **LangChain** | Four customer requests: covered, value gap, attribute gap, unresolved; exact quotations and a saved checkpoint | None after installing below; model answers are synthetic fixtures |
| **Meilisearch** | A real index read: attributes, typed values, exact descriptions, null versus missing | Docker or an existing disposable local Meilisearch service |

These examples verify integration. They do not measure a model's accuracy.

## 1. Clone and install

Use **Git and Python 3.11–3.13** for the tested setup. Installation downloads Python
packages; the LangChain demo itself makes no network or model calls. Run every
command from the repository root. No environment activation is needed.

**macOS / Linux / WSL**

```sh
git clone https://github.com/jhuret1/pilon.git
cd pilon
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[langchain]'
.venv/bin/python examples/langchain/offline_demo.py --output-dir runtime/langchain-demo
```

**Windows PowerShell**

```powershell
git clone https://github.com/jhuret1/pilon.git
cd pilon
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[langchain]"
.\.venv\Scripts\python.exe examples/langchain/offline_demo.py --output-dir runtime/langchain-demo
```

## 2. Open the LangChain result

Open **`runtime/langchain-demo/report.html`** in a browser. It contains:

| Request | Expected result |
| --- | --- |
| `cordless drill` | Covered: `Power = cordless` already exists |
| `solar drill` | Value not observed: reuse `Power`, investigate `solar` |
| `repairable drill` | Attribute not observed: investigate `repairability` |
| `Does model 42 fit?` | Needs clarification: the product and fit target are ambiguous |

Repeat the last command. Expect `cached_reviews: 4`, `pending_reviews: 0`; the
stored invocation count remains four. Those were local fixture invocations,
**not four paid API calls**. `report.json`, `report.csv` and exact decisions remain
next to the HTML report. You do not need the PILON web server.

## 3. Try a real Meilisearch index

In a second terminal, start Docker and run this one-line command. It keeps the
service attached to the terminal, bound only to your computer's loopback address:

```sh
docker run --rm --name pilon-meili-demo -p 127.0.0.1:17700:7700 -e MEILI_NO_ANALYTICS=true getmeili/meilisearch:v1.59.0
```

Back in the first terminal, run **one** command for your platform:

```sh
# macOS / Linux / WSL
.venv/bin/python scripts/check_meilisearch.py --url http://127.0.0.1:17700 --output-dir runtime/meilisearch-demo
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe scripts/check_meilisearch.py --url http://127.0.0.1:17700 --output-dir runtime/meilisearch-demo
```

The checker creates its own uniquely named index with four fictional products,
reads it through the adapter, checks pagination and source integrity, then removes
that index. Existing indexes are untouched. The adapter itself only makes reads;
the fixture setup and cleanup are explicit parts of this checker.

Open **`runtime/meilisearch-demo/report.html`**. Expect `power` values `corded` and
`cordless`, one null and one missing power field; boolean and numeric fields keep
their types. Exact descriptions and `model.json`, `records.json`, `snapshot.json`
are also exported. This test makes **zero model calls**. Press **Ctrl+C** in the
Docker terminal afterward; the temporary container removes itself.

**Using Docker inside WSL?** Run the clone, Python environment, Docker and test
commands inside the same WSL distribution. A Windows Python environment and a WSL
Python environment are separate; loopback forwarding is not always available.

## 4. Connect your own inputs

- [Meilisearch source and inference configuration](integrations.md#meilisearch-inspect-the-index-you-already-serve): choose the fields, query CSV and provider. Preview and source reads do not invoke a model; only `--execute` does.
- [Your LangChain model and Documents](integrations.md#langchain-keep-your-existing-model): keep your provider and credentials, supply stable source IDs, then preview the run.
- [Read a snapshot without inference](../examples/meilisearch/README.md): use the read-only example with your index credentials.

## If something fails

| Symptom | Fix |
| --- | --- |
| `No module named pilon` or LangChain missing | Use the same `.venv` Python for installation and execution; install `.[langchain]` from the directory containing `pyproject.toml`. |
| Docker unavailable | Start Docker. LangChain needs no Docker and can be tested independently. |
| Port 17700 already used | Choose another host port in `-p 127.0.0.1:17701:7700` and pass the same port in `--url`. |
| Meilisearch unreachable | Keep its terminal open; wait for startup. With WSL, run Docker and the checker in the same distribution. |
| Meilisearch requires authentication | Use the disposable demo server for this checker; use `read_snapshot.py` for your authenticated existing index. |
| Checkpoint changed after a code/model update | Use a new output directory, such as `runtime/langchain-demo-2`; keep the old report for comparison. |
| A snapshot output already exists | Choose a new filename; the read-only snapshot example deliberately refuses replacement. |

Generated outputs stay in ignored `runtime/`, so trying the examples leaves the
tracked checkout clean. No dataset from the original accommodation project is
used or distributed.
