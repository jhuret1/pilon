"""Install pilon-discovery[orchestration] and examples/pilon-ext-demo first.

Run this file with Python; Prefect uses your configured local/remote environment.
The demo extractor is offline. PILON owns the durable cache in the shared DB.
"""
from prefect import flow, task
from pilon.runtime import LocalRuntime
from pilon.sdk import ExtractorSpec, FactContract, Signal, load_plugin


@task(retries=0, persist_result=False, cache_policy=None)
def extract_once(db: str):
    signal = Signal(id="prefect-demo", source="fixture", category="bags", role="catalog",
                    product_id="bag-1", text="Laptop size: 16-inch")
    fact = FactContract(key="laptop_size", definition="Labelled laptop size", category="bags",
                        values=("16-inch",), aliases=("Laptop size",))
    # UNKNOWN_OUTCOME propagates; uncertain calls require explicit reconciliation.
    with LocalRuntime(db) as runtime:
        return runtime.run(signal, fact, load_plugin("demo_extractor")(),
                           spec=ExtractorSpec(name="demo_extractor", version="0.1.0"))


@flow(retries=0, persist_result=False)
def demo(db: str = "runtime/prefect-demo.sqlite"):
    first = extract_once(db)
    resumed = extract_once(db)  # Reopened runtime, same fingerprint: no extractor call.
    assert first == resumed
    return resumed.model_dump(mode="json")


if __name__ == "__main__":
    print(demo())
