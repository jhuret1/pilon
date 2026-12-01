PYTHON ?= python
.PHONY: bench-verify bench-dry-run bench-run bench-replay bench-report

bench-verify:
	$(PYTHON) -m experiments.campaign verify

bench-dry-run:
	$(PYTHON) -m experiments.campaign dry-run --scope pilot

bench-run:
	$(PYTHON) -m experiments.campaign run --arm B0 --scope dev

bench-replay:
	$(PYTHON) -m experiments.campaign replay --run-dir experiments/results/b0-dev

bench-report:
	$(PYTHON) -m experiments.campaign report --run-dir experiments/results/b0-dev
