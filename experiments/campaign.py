"""Execute and replay the preregistered development campaign from the checkout."""
import argparse
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
import tracemalloc
from uuid import uuid4

from . import manifest
from .authoring import load, save
from .corpus import DOMAINS, materialize_expected, read_lines

# These experiments run against the same checkout whose source hashes we record.
sys.path.insert(0, str(manifest.ROOT / "src"))
from pilon.providers import ProviderError
from .budget import BudgetLedger, OpenRouterGateway
from .components import dependency_state
from .pipelines import run_variant
from .reporting import export_report
from .scoring import score


ARMS = ("B0", "B1", "P0", "P1")
RUNTIME = manifest.ROOT / "runtime/experiment-campaign"
CAMPAIGN_LEDGER = RUNTIME / "budget.sqlite3"
DATA_FILES = ("model.json", "requests.jsonl", "products.jsonl")
KEY = "OPENROUTER_API_KEY"


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def public_manifest():
    frozen = load(manifest.MANIFEST)
    _check(frozen["protocol_sha256"] == manifest.digest(manifest.PROTOCOL), "Frozen protocol changed.")
    for domain in DOMAINS:
        for name in DATA_FILES:
            _check(manifest.digest(manifest.DEV / domain / name) ==
                   frozen["domains"][domain]["dev"]["hashes"][name], f"Changed input {domain}/{name}")
    return frozen


def select_requests(rows, domain, scope, protocol, stability=False):
    """Round-robin sampling over deterministically hash-ordered family decks."""
    _check(len({r["id"] for r in rows}) == len(rows), "Duplicate request ID")
    if scope == "dev":
        _check(not stability, "Stability applies only to the pilot slice.")
        return rows
    _check(scope == "pilot", "Unknown scope")
    seed = protocol["seed"]
    groups = defaultdict(list)
    for row in rows:
        groups[row["family"]].append(row)
    decks = deque(deque(sorted(groups[f], key=lambda r: (manifest.identity([seed, domain, f, r["id"]]), r["id"])))
                  for f in sorted(groups, key=lambda f: (manifest.identity([seed, domain, f]), f)))
    limit = 1 if stability else protocol["pilot"]["requests_per_domain"]
    _check(len(rows) >= limit, f"Insufficient requests for the pilot in {domain}")
    selected = []
    while len(selected) < limit:
        deck = decks.popleft()
        selected.append(deck.popleft())
        if deck:
            decks.append(deck)
    return selected


def sources(domain, scope, protocol, stability=False):
    _check(domain in DOMAINS, "Unknown development domain.")
    root = manifest.DEV / domain
    rows = select_requests(read_lines(root / "requests.jsonl"), domain, scope, protocol, stability)
    families = {r["family"] for r in rows}
    products = [r for r in read_lines(root / "products.jsonl") if r["family"] in families]
    return load(root / "model.json"), rows, products


def code_hashes():
    root = manifest.ROOT
    files = [root / "experiments" / name for name in (
        "campaign.py", "authoring.py", "budget.py", "components.py", "corpus.py", "manifest.py",
        "pipelines.py", "reporting.py", "scoring.py")]
    files.extend(sorted((root / "src/pilon").rglob("*.py")))
    return {path.relative_to(root).as_posix(): manifest.digest(path) for path in files}


def source_hash(frozen, domain):
    hashes = frozen["domains"][domain]["dev"]["hashes"]
    return manifest.identity([domain, frozen["protocol_sha256"], {f: hashes[f] for f in DATA_FILES}])


def dry_plan(args):
    frozen = public_manifest()
    protocol = load(manifest.PROTOCOL)
    domains = {}
    for domain in DOMAINS:
        _, rows, products = sources(domain, args.scope, protocol)
        counts = Counter(p["family"] for p in products)
        domains[domain] = dict(case_ids=[r["id"] for r in rows], cases_by_family=dict(Counter(r["family"] for r in rows)),
                               product_records_by_family=dict(counts), source_sha256=source_hash(frozen, domain))
    count = sum(len(d["case_ids"]) for d in domains.values())
    arms = {}
    for arm in ([args.arm] if args.arm else ARMS):
        bound = 0 if arm == "B0" else count
        arms[arm] = dict(planned_requests=count, semantic_calls=bound, extraction_calls=None if arm == "P1" else 0,
                         extraction_calls_note="candidate-dependent" if arm == "P1" else "",
                         component=dependency_state("langextract") if arm == "P1" else None)
    return dict(mode="dry-run", split="dev", scope=args.scope, domains=domains, arms=arms,
                provider_calls=0, billed_usd=0, regime="common", protocol_sha256=frozen["protocol_sha256"])


@contextmanager
def credentials(path):
    previous = os.environ.get(KEY)
    if path is not None:
        # Never source dotenv as a shell program or import unrelated variables.
        with Path(path).open(encoding="utf-8-sig") as stream:
            values = [line.rstrip("\r\n").removeprefix(KEY + "=") for line in stream if line.startswith(KEY + "=")]
        _check(len(values) == 1, "The env file must contain one exact OPENROUTER_API_KEY= entry.")
        value = values[0]
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
    else:
        value = previous
    _check(value and re.fullmatch(r"[A-Za-z0-9._~+/=-]+", value), "Missing or invalid OPENROUTER_API_KEY.")
    try:
        os.environ[KEY] = value
        yield
    finally:
        if previous is None:
            os.environ.pop(KEY, None)
        else:
            os.environ[KEY] = previous


class RunLedger(BudgetLedger):
    """Attribute atomic reservations and cache hits to this caller, even during concurrent runs."""

    def __init__(self, path, cap_usd):
        super().__init__(path, cap_usd)
        self.ids = []
        self.hits = []

    def _warm_hit(self, key, stage):
        value = super()._warm_hit(key, stage)
        if value is not None:
            self.hits.append(dict(stage=stage, cache_key=key))
        return value

    def _reserve(self, key, stage, mode, reserve, price):
        attempt, value = super()._reserve(key, stage, mode, reserve, price)
        if attempt is None:
            self.hits.append(dict(stage=stage, cache_key=key))
        else:
            self.ids.append(attempt)
        return attempt, value

    def owned_receipts(self):
        owned = set(self.ids)
        receipts = [r for r in self.receipts() if r["id"] in owned]
        _check(len(receipts) == len(self.ids), "Missing receipt for a run reservation.")
        return receipts


def accounting(receipts, hits):
    known = sum((Decimal(r["billed"]) for r in receipts if r["billed"] is not None), Decimal(0))
    unknown = sum(r["billed"] is None for r in receipts)
    times = sorted(r["elapsed"] for r in receipts if r["elapsed"] is not None)
    billing = dict(billed_usd=None if unknown else float(known), known_billed_usd=float(known),
                   unknown_cost_calls=unknown, receipts=receipts, cache_hits=hits)
    usage = dict(attempts=len(receipts), cache_hits=len(hits), retries=sum(r["retry_of"] is not None for r in receipts),
                 failed_calls=sum(r["state"] != "success" for r in receipts),
                 p50_latency_s=statistics.median(times) if times else None,
                 p95_latency_s=times[(95 * len(times) + 99) // 100 - 1] if times else None)
    for name in ("input_tokens", "output_tokens", "reasoning_tokens"):
        usage[name] = sum(r[name] for r in receipts) if all(r[name] is not None for r in receipts) else None
    return billing, usage


class ChatTape:
    """Save only structured outputs and input identities. Replay checks call order and content."""

    def __init__(self, gateway=None, entries=None):
        self.gateway = gateway
        self.entries = [] if entries is None else entries
        self.position = 0
        self.error = None

    def __call__(self, stage, messages, schema):
        if self.error:
            raise self.error
        request_hash = manifest.identity([stage, messages, schema])
        try:
            if self.gateway is not None:
                reply = self.gateway.chat(stage, messages, schema)
                self.entries.append(dict(stage=stage, request_sha256=request_hash, response=deepcopy(reply)))
            else:
                _check(self.position < len(self.entries), "Replay made an unrecorded inference call.")
                entry = self.entries[self.position]
                _check((entry["stage"], entry["request_sha256"]) == (stage, request_hash), "Replay call mismatch.")
                reply = deepcopy(entry["response"])
            self.position += 1
            return reply
        except Exception as exc:
            # Adapters record their own per-case failures. Latch infrastructure failures so
            # they stop spending immediately and cannot be scored as completed measurements.
            self.error = exc if isinstance(exc, (ProviderError, ValueError)) else RuntimeError("Inference failed.")
            raise self.error

    def verify_complete(self):
        if self.error is not None:
            raise self.error
        _check(self.position == len(self.entries), "Replay left unused inference replies.")


def predict(config, model, rows, products, tape):
    result = run_variant(config["arm"], model=model, requests=rows, products=products, regime="common",
                         chat=tape if config["arm"] != "B0" else None)
    return result


def evaluate(domain, packet, rows, products, protocol):
    # This is the only scoring entry point. The adapters never receive either evaluator file.
    cases = {row["id"] for row in rows}
    criteria = [c for c in load(manifest.DEV / domain / "expected.json")["criteria"] if c["request_id"] in cases]
    expected = materialize_expected(criteria, read_lines(manifest.DEV / domain / "catalog-facts.jsonl"))
    return score(expected, packet, rows, products, bootstrap_samples=protocol["uncertainty"]["paired_bootstrap_draws"],
                 seed=protocol["seed"])


def fresh_directory(path, prefix):
    path = Path(path) if path is not None else RUNTIME / "runs" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + prefix + "-" + uuid4().hex[:10])
    path.mkdir(parents=True, exist_ok=False)
    return path


def config_for(args):
    live = args.arm != "B0"
    if live:
        _check(args.execute and args.scope == "pilot", "Live arms require --execute --scope pilot.")
        _check(args.model and args.provider, "A live run requires an explicit --model and --provider.")
        _check(Decimal(0) < args.budget_usd <= Decimal(7), "The shared budget must be positive and at most USD 7.")
        _check(args.max_output_tokens > 0, "A positive completion token cap is required.")
    if args.stability_replicate:
        _check(args.scope == "pilot" and args.cache_mode == "cold", "Stability requires --scope pilot --cache-mode cold.")
    component = dependency_state("langextract") if args.arm == "P1" else None
    if component:
        _check(component["state"] == "available", "P1 requires LangExtract: " + component["reason"])
    return dict(arm=args.arm, split="dev", scope=args.scope, phase="stability" if args.stability_replicate else args.scope,
                regime="common", cache_mode=args.cache_mode, replicate=args.stability_replicate or "",
                component=component, model=args.model if live else None, provider=args.provider if live else None,
                tier="cheap" if live else None, budget_usd=str(args.budget_usd) if live else None,
                max_output_tokens=args.max_output_tokens if live else None)


def run_domains(config, frozen, protocol, code, directory):
    live = config["arm"] != "B0"
    for domain in DOMAINS:
        model, rows, products = sources(domain, config["scope"], protocol, bool(config["replicate"]))
        ledger = RunLedger(CAMPAIGN_LEDGER, config["budget_usd"]) if live else None
        gateway = OpenRouterGateway(ledger, model=config["model"], provider=config["provider"], tier=config["tier"],
                                    source_hash=source_hash(frozen, domain), prompt_version=manifest.identity(code),
                                    max_output_tokens=config["max_output_tokens"], cache_mode=config["cache_mode"]) if live else None
        tape = ChatTape(gateway)
        started, cpu_started = time.perf_counter(), time.process_time()
        tracemalloc.start()
        try:
            prediction = predict(config, model, rows, products, tape)
        finally:
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        stats = dict(wall_seconds=time.perf_counter() - started, cpu_seconds=time.process_time() - cpu_started,
                     memory_peak_bytes=peak, memory_measurement="tracemalloc peak Python allocations")
        billing, usage = accounting(ledger.owned_receipts() if live else [], ledger.hits if live else [])
        raw = dict(domain=domain, case_ids=[r["id"] for r in rows], prediction=prediction, replies=tape.entries,
                   source_sha256=source_hash(frozen, domain), stats=stats, billing=billing, usage=usage)
        save(directory / f"{domain}.raw.json", raw)
        tape.verify_complete()
        _check(not live or tape.entries, "The live arm produced no measured inference.")


def scored_rows(directory, metadata, frozen, protocol):
    config = metadata["config"]
    rows_out = []
    for domain in DOMAINS:
        path = directory / f"{domain}.raw.json"
        _check(manifest.digest(path) == metadata["raw_sha256"][domain], "Saved prediction checksum mismatch.")
        raw = load(path)
        model, rows, products = sources(domain, config["scope"], protocol, bool(config["replicate"]))
        _check(raw["domain"] == domain and raw["source_sha256"] == source_hash(frozen, domain) and
               raw["case_ids"] == [r["id"] for r in rows], "Replay source or case set changed.")
        tape = ChatTape(entries=raw["replies"])
        replayed = predict(config, model, rows, products, tape)
        tape.verify_complete()
        _check(manifest.identity(replayed) == manifest.identity(raw["prediction"]), "Replay prediction differs.")
        metrics = evaluate(domain, replayed, rows, products, protocol)
        rows_out.append(dict(variant=config["arm"], domain=domain, split="dev", phase=config["phase"],
                             regime="common", cache_mode=config["cache_mode"], replicate=config["replicate"],
                             case_ids=raw["case_ids"], metrics=metrics, stats=raw["stats"], billing=raw["billing"],
                             usage=raw["usage"], replay_verified=True, protocol_sha256=frozen["protocol_sha256"],
                             config_sha256=metadata["config_sha256"], code_sha256=metadata["code_sha256"]))
    return rows_out


def run(args):
    config = config_for(args)
    frozen = public_manifest()
    protocol = load(manifest.PROTOCOL)
    code = code_hashes()
    directory = fresh_directory(args.out, args.arm.lower())
    metadata = dict(version=1, config=config, config_sha256=manifest.identity(config), code=code,
                    code_sha256=manifest.identity(code), manifest_sha256=manifest.digest(manifest.MANIFEST),
                    protocol_sha256=frozen["protocol_sha256"], status="running")
    save(directory / "run.json", metadata)
    try:
        if args.arm == "B0":
            run_domains(config, frozen, protocol, code, directory)
        else:
            with credentials(args.env_file):
                run_domains(config, frozen, protocol, code, directory)
        manifest.verify()  # evaluator integrity check after recording all domain predictions
        metadata["raw_sha256"] = {d: manifest.digest(directory / f"{d}.raw.json") for d in DOMAINS}
        records = scored_rows(directory, metadata, frozen, protocol)
        save(directory / "scored.json", records)
        metadata["scored_sha256"] = manifest.digest(directory / "scored.json")
        export_report(records, directory)
        metadata["status"] = "complete"
    except Exception as exc:
        metadata.update(status="failed", failure_type=type(exc).__name__)
        raise
    finally:
        save(directory / "run.json", metadata)
    return dict(run_dir=str(directory.resolve()), status="complete", replay_verified=True,
                cases=sum(len(r["case_ids"]) for r in records))


def replay(directory):
    meta = load(directory / "run.json")
    _check(meta["version"] == 1 and meta["status"] == "complete", "Run is incomplete or unsupported.")
    _check(meta["config_sha256"] == manifest.identity(meta["config"]), "Run configuration checksum mismatch.")
    code = code_hashes()
    _check(meta["code"] == code and meta["code_sha256"] == manifest.identity(code), "Campaign source code changed.")
    _check(meta["manifest_sha256"] == manifest.digest(manifest.MANIFEST), "Frozen manifest changed.")
    frozen = manifest.verify()
    _check(meta["protocol_sha256"] == frozen["protocol_sha256"], "Protocol checksum mismatch.")
    _check(meta["scored_sha256"] == manifest.digest(directory / "scored.json"), "Saved scores checksum mismatch.")
    scored = scored_rows(directory, meta, frozen, load(manifest.PROTOCOL))
    _check(manifest.identity(scored) == manifest.identity(load(directory / "scored.json")), "Replayed scores differ.")
    return scored


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", help="Verify preregistered development inputs and evaluator files.")
    dry = commands.add_parser("dry-run", help="Plan selected public cases without a client or credentials.")
    dry.add_argument("--arm", choices=ARMS)
    dry.add_argument("--scope", choices=("pilot", "dev"), default="pilot")
    dry.add_argument("--out", type=Path, help="New directory for plan.json (default: stdout).")
    execute = commands.add_parser("run", help="Run B0 locally or an explicitly pinned live pilot.")
    execute.add_argument("--arm", choices=ARMS, default="B0")
    execute.add_argument("--scope", choices=("pilot", "dev"), default="dev")
    execute.add_argument("--execute", action="store_true", help="Allow live inference on the selected pilot.")
    execute.add_argument("--env-file", type=Path)
    execute.add_argument("--model")
    execute.add_argument("--provider")
    execute.add_argument("--budget-usd", type=Decimal, default=Decimal(7))
    execute.add_argument("--max-output-tokens", type=int, default=1024)
    execute.add_argument("--cache-mode", choices=("cold", "warm"), default="cold")
    execute.add_argument("--stability-replicate", type=int, choices=(1, 2, 3))
    execute.add_argument("--out", type=Path, help="New output directory.")
    replay_cmd = commands.add_parser("replay", help="Re-execute recorded replies and check stored predictions and scores.")
    replay_cmd.add_argument("--run-dir", type=Path, required=True)
    report_cmd = commands.add_parser("report", help="Export replay-verified measurements from one or more runs.")
    report_cmd.add_argument("--run-dir", type=Path, action="append", required=True)
    report_cmd.add_argument("--out", type=Path, help="New directory for combined reports.")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "verify":
            frozen = manifest.verify()
            result = dict(status="verified", split="dev", protocol_sha256=frozen["protocol_sha256"], domains=list(DOMAINS))
        elif args.command == "dry-run":
            result = dry_plan(args)
            if args.out:
                directory = fresh_directory(args.out, "plan")
                save(directory / "plan.json", result)
        elif args.command == "run":
            result = run(args)
        elif args.command == "replay":
            records = replay(args.run_dir)
            result = dict(status="replay_verified", cases=sum(len(r["case_ids"]) for r in records))
        else:
            paths = [p.resolve() for p in args.run_dir]
            _check(len(set(paths)) == len(paths), "Duplicate run directory.")
            records = [record for path in paths for record in replay(path)]
            dest = fresh_directory(args.out, "report") if args.out or len(paths) > 1 else paths[0]
            result = {k: str(v.resolve()) for k, v in export_report(records, dest).items()}
        print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
        return 0
    except (ValueError, ProviderError, OSError, RuntimeError, KeyError, ArithmeticError) as exc:
        print(f"Campaign failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
