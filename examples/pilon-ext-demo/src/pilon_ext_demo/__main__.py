"""Run the installed plugin on a fixed, local fixture: python -m pilon_ext_demo."""
import json

from pilon.sdk import FactContract, Signal, load_plugin


def main():
    factory = load_plugin("demo_extractor")
    extractor = factory()
    signal = Signal(id="demo-1", source="local-fixture", category="laptops", role="catalog",
                    product_id="demo-laptop", text="Laptop size: 16-inch")
    fact = FactContract(key="laptop_size", definition="Literal labelled laptop size",
                        category="laptops", aliases=("Laptop size",), values=("16-inch", "14-inch"))
    result = extractor.extract(signal, fact).verify(signal, fact)
    print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
