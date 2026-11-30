# Runnable integrations

| Example | What it proves | Requires |
| --- | --- | --- |
| [Meilisearch](meilisearch/README.md) | Read-only index observations, typed values and source scope | An existing or disposable local index; no model for snapshot reads |
| [LangChain](langchain/README.md) | Your model and Documents through PILON's grounded Benchmark | Optional `langchain` extra; offline demo needs no credentials |
| [Independent SDK plugin](pilon-ext-demo/README.md) | Install an extension separately and reuse durable results | Base SDK |
| [Prefect flow](prefect_flow.py) | External orchestration around the existing runtime | Optional `orchestration` extra; local service |

Start with the [integration quickstarts](../docs/integrations.md). Keep generated
outputs under `runtime/`; these examples contain synthetic fixtures only.
