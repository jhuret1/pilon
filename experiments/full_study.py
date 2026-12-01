"""Plan full frozen cohorts and lock blind predictions for a separate evaluator."""
import argparse
from collections import Counter
from contextlib import closing, nullcontext
from copy import copy
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

from . import campaign, custody, manifest
from .authoring import load
from .corpus import DOMAINS
from .pipelines import run_variant


QUOTAS = {"dev": 100, "heldout": 200}
VISIBLE = manifest.VISIBLE
check = campaign._check


def write(path, data, *, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if exclusive:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(encoded)
    else:
        tmp = path.with_name(path.name + "." + uuid4().hex)
        tmp.write_text(encoded, encoding="utf-8", newline="\n")
        os.replace(tmp, path)


def frozen_cohort(split):
    data = load(manifest.MANIFEST)
    check(data["protocol_sha256"] == manifest.digest(manifest.PROTOCOL), "Frozen protocol changed.")
    name = "test" if split == "heldout" else "dev"
    domains = {d: data["domains"][d][name] for d in DOMAINS}
    check(all(v["counts"]["requests"] == QUOTAS[split] for v in domains.values()), "Frozen cohort quota mismatch.")
    return data, domains


def public_bytes(path, expected):
    check(path.is_file() and not path.is_symlink() and path.resolve() == path.absolute(), "Invalid visible input path.")
    blob = path.read_bytes()
    check(hashlib.sha256(blob).hexdigest() == expected, "Frozen visible input mismatch: " + path.name)
    return blob


def visible_data(root, domains, *, exact):
    root = root.absolute()
    if exact:
        check(root.resolve() == root and {p.name for p in root.iterdir()} == set(DOMAINS),
              "Use a clean visible export containing exactly the three domain directories.")
    result = {}
    for domain, spec in domains.items():
        folder = root / domain
        if exact:
            check({p.name for p in folder.iterdir()} == set(VISIBLE),
                  "The predictor export must contain exactly model.json, requests.jsonl and products.jsonl per domain.")
        files = {f: public_bytes(folder / f, spec["hashes"][f]) for f in VISIBLE}
        model = json.loads(files["model.json"])
        requests, products = ([json.loads(line) for line in files[key].splitlines() if line.strip()]
                              for key in ("requests.jsonl", "products.jsonl"))
        ids = [r["id"] for r in requests]
        check(len(ids) == len(set(ids)) == spec["counts"]["requests"] and all(isinstance(i, str) and i for i in ids),
              "Incomplete or repeated case IDs: " + domain)
        check(len(products) == len({p["id"] for p in products}) == spec["counts"]["product_records"],
              "Incomplete or repeated product records: " + domain)
        result[domain] = (model, requests, products)
    return result


def source_id(domain, frozen, spec):
    return manifest.identity([domain, frozen["protocol_sha256"], {f: spec["hashes"][f] for f in VISIBLE}])


def settings(arm, model, provider, tokens, adaptive=False):
    if arm == "B0":
        check(not model and not provider, "B0 uses the local deterministic model.")
    else:
        check(model and provider and tokens > 0, "Paid arms require a pinned --model, --provider and positive token cap.")
    config = dict(variant=arm, model=model or "local-deterministic", provider=provider, tier="cheap" if provider else None,
                  max_output_tokens=tokens if provider else None, regime="common", adaptive_sha256=None)
    if adaptive:
        from . import resumable_pilot
        check(arm in ("B1", "P0") and tokens == 4096, "The adaptive pilot policy requires B1/P0 with 4096 base tokens.")
        config["adaptive_sha256"] = manifest.digest(Path(resumable_pilot.__file__))
    return config


def reference(report, arm, cfg):
    data = load(report)
    for phase in ("dev", "pilot"):
        size = 100 if phase == "dev" else 10
        rows = [r for r in data["measured_runs"] if r["variant"] == arm and r["split"] == "dev" and r["phase"] == phase
                and r["regime"] == "common" and not r.get("replicate")]
        if (len(rows) == len(DOMAINS) and {r["domain"] for r in rows} == set(DOMAINS)
                and all(len(r["case_ids"]) == len(set(r["case_ids"])) == r["metrics"]["coverage"]["requests"] == size
                        and r.get("replay_verified") is True for r in rows)):
            check(all(r.get("protocol_sha256") == manifest.digest(manifest.PROTOCOL) for r in rows),
                  "Reference report uses another frozen protocol.")
            if phase == "dev" and arm != "B0":
                check(all(r.get("settings_sha256") == manifest.identity(cfg) for r in rows),
                      "Paid full development results must prove the selected model, provider and policy.")
            return phase, {r["domain"]: sorted(r["case_ids"]) for r in rows}
    raise ValueError("Selection requires a replay-verified pilot or full development report for that arm.")


def select(args):
    config = settings(args.arm, args.model, args.provider, args.max_output_tokens, args.adaptive)
    ref = args.dev_report.resolve()
    phase, ids = reference(ref, args.arm, config)
    frozen, dev = frozen_cohort("dev")
    for d, spec in dev.items():
        root = args.reference_inputs or manifest.DEV
        source = public_bytes(root / d / "requests.jsonl", spec["hashes"]["requests.jsonl"])
        requests = [json.loads(line) for line in source.splitlines() if line.strip()]
        selected = campaign.select_requests(requests, d, phase, load(manifest.PROTOCOL))
        check(ids[d] == sorted(r["id"] for r in selected), "Reference report used different frozen cases.")
    plan = dict(**config, settings=config, settings_sha256=manifest.identity(config),
                dev_report_sha256=manifest.digest(ref), dev_report_phase=phase, reference_cases_sha256=manifest.identity(ids),
                dev_report_path=os.path.relpath(ref, args.out.absolute().parent) if ref.drive == args.out.absolute().drive else str(ref),
                corpus_sha256=manifest.digest(manifest.MANIFEST), protocol_sha256=manifest.digest(manifest.PROTOCOL),
                campaign_code_sha256=manifest.identity(campaign.code_hashes()),
                full_study_sha256=manifest.digest(Path(__file__)))
    write(args.out, plan, exclusive=True)
    return dict(selection=str(args.out.resolve()), selection_sha256=manifest.digest(args.out))


def selections(paths, split, reports):
    plans = {}
    reports = {manifest.digest(p): p for p in reports}
    code = manifest.identity(campaign.code_hashes())
    for path in paths:
        plan = load(path)
        arm = plan["variant"]
        check(arm in campaign.ARMS and arm not in plans, "Choose each supported arm exactly once.")
        cfg = settings(arm, None if arm == "B0" else plan["model"], plan["provider"], plan["max_output_tokens"],
                       bool(plan.get("adaptive_sha256")))
        check(all(plan[k] == v for k, v in cfg.items()) and cfg == plan["settings"]
              and manifest.identity(cfg) == plan["settings_sha256"], "Selected settings changed.")
        check(plan["corpus_sha256"] == manifest.digest(manifest.MANIFEST) and
              plan["protocol_sha256"] == manifest.digest(manifest.PROTOCOL) and
              plan["campaign_code_sha256"] == code and plan["full_study_sha256"] == manifest.digest(Path(__file__)),
              "Selection provenance differs from the frozen code or corpus.")
        ref = reports.get(plan["dev_report_sha256"], path.parent / plan["dev_report_path"])
        check(manifest.digest(ref) == plan["dev_report_sha256"], "Development report checksum mismatch.")
        phase, ids = reference(ref, arm, cfg)
        check(phase == plan["dev_report_phase"] and manifest.identity(ids) == plan["reference_cases_sha256"]
              and (split == "dev" or phase == "dev"),
              "Held-out selection requires a completed full development report for each selected arm.")
        if arm == "P1":
            check(campaign.dependency_state("langextract")["state"] == "available", "P1 requires LangExtract.")
        plans[arm] = plan
    return plans


class OutputLimitExhausted(Exception):
    """A measured case outcome after both permitted completions ended at their cap."""


def capped_case(event, stage, request_hash):
    from .resumable_pilot import BASE, EXPANDED, STAGES
    from .budget import _units
    if not event or event["status"] != "failed" or stage not in STAGES or event["stage"] != stage:
        return False
    if event["request_sha256"] != request_hash or event["selected_cap"] != EXPANDED or len(event["receipts"]) != 2:
        return False
    for r, cap, key, identifier in zip(event["receipts"], (BASE, EXPANDED),
                                       ("base_key", "expanded_key"), ("prior_receipt_id", "expanded_receipt_id")):
        if not (r["id"] == event[identifier] and r["cache_key"] == event[key] and r["cap"] == cap
                and r["state"] == "failed" and r["finish"] == "length" and r["output_tokens"] == cap
                and r["billed"] is not None and 0 < r["charge"] == _units(Decimal(r["billed"])) <= r["reserve"]
                and type(r["input_tokens"]) is int and r["input_tokens"] >= 0):
            return False
    return event["prior_receipt_id"] < event["expanded_receipt_id"]


class StudyTape(campaign.ChatTape):
    """Record verified terminal outcomes distinctly from model replies and transport errors."""

    def __init__(self, *, gateway=None, entries=None, events):
        super().__init__(gateway=gateway, entries=entries)
        self.events = events

    def __call__(self, stage, messages, schema):
        if self.error is not None:
            raise self.error
        signature = manifest.identity([stage, messages, schema])
        if self.gateway is None:
            entry = self.entries[self.position] if self.position < len(self.entries) else {}
            if "terminal_event_sha256" not in entry:
                return super().__call__(stage, messages, schema)
            event = self.events[self.position] if self.position < len(self.events) else None
            if (entry.get("stage") != stage or entry.get("request_sha256") != signature
                    or not capped_case(event, stage, signature) or manifest.identity(event) != entry["terminal_event_sha256"]):
                self.error = ValueError("Terminal case lacks its two matching truncation receipts.")
                raise self.error
            self.position += 1
            raise OutputLimitExhausted()
        try:
            return super().__call__(stage, messages, schema)
        except campaign.ProviderError:
            event = self.events[-1] if self.events else None
            if not capped_case(event, stage, signature):
                raise
            if self.gateway.ledger.inspect(event["base_key"], event["expanded_key"])[0]:
                raise
            self.entries.append(dict(stage=stage, request_sha256=signature, terminal_event_sha256=manifest.identity(event)))
            self.error = None
            self.position += 1
            raise OutputLimitExhausted() from None


def complete(packet, ids, arm, replies):
    check(isinstance(packet, dict) and all(isinstance(packet.get(k), list) for k in
          ("criteria", "opportunities", "assignments", "errors")), "Invalid prediction packet.")
    actual = {r.get("request_id") for r in packet["criteria"]}
    terminal_ids = [e.get("request_id") for e in packet["errors"]
                    if e.get("variant") == arm and e.get("stage") == {"B1": "b1_single_pass", "P0": "p0_semantic_review"}.get(arm)
                    and e.get("reason") == "OutputLimitExhausted"]
    check(len(set(terminal_ids)) == len(terminal_ids) == sum("terminal_event_sha256" in r for r in replies)
          and not actual.intersection(terminal_ids), "Recorded terminal outcomes differ from adapter errors.")
    actual.update(terminal_ids)
    if arm == "B1":
        # A paid, replayed answer can fail B1's output validation. Keep that case
        # in the denominator when the adapter explicitly recorded the failure.
        check(len(replies) == len(ids) and all(r["stage"] == "b1_single_pass" for r in replies),
              "Missing B1 inference response for a frozen case.")
        actual.update(e.get("request_id") for e in packet["errors"]
                      if e.get("variant") == "B1" and e.get("stage") == "b1_single_pass"
                      and e.get("reason") == "ValueError")
    check(actual == set(ids), "Incomplete or foreign prediction case IDs.")
    check(not any(e.get("stage") in ("component_preflight", "extract", "projection") for e in packet["errors"]),
          "Incomplete component or projection stage; see the raw attempt.")


def gateway(ledger, plan, src, mode, audit=None):
    kwargs = dict(model=plan["model"], provider=plan["provider"], tier=plan["tier"],
                                      source_hash=src, prompt_version=plan["campaign_code_sha256"],
                                      max_output_tokens=plan["max_output_tokens"], cache_mode=mode)
    if plan.get("adaptive_sha256") and audit is not None:
        from .resumable_pilot import AdaptiveGateway
        return AdaptiveGateway.make(ledger, **kwargs, audit=audit)
    return campaign.OpenRouterGateway(ledger, **kwargs)


def durable_ledger(path):
    path = path or campaign.CAMPAIGN_LEDGER
    check(path.is_absolute() and path.is_file(), "Supply the existing absolute shared ledger that funded the pilots.")
    if campaign.CAMPAIGN_LEDGER.is_file():
        check(path.samefile(campaign.CAMPAIGN_LEDGER), "Another ledger already owns this checkout's campaign.")
    return path.resolve()


class PilotAudit(campaign.ChatTape):
    """Reconstruct gateway request keys offline and verify replies against durable successful attempts."""

    def __init__(self, entries, gate, db, events=None):
        super().__init__(entries=entries)
        self.gate, self.db, self.keys, self.cost = gate, db, [], Decimal(0)
        self.events, self.owned, self.hits, self.seen = events, set(), [], set()

    def verify_event(self, stage, messages, schema, reply):
        from . import resumable_pilot as adaptive
        gate = self.gate
        event = self.events[self.position - 1]
        check(event["request_sha256"] == manifest.identity([stage, messages, schema]) and event["stage"] == stage
              and event["source_sha256"] == gate.source_hash and event["prompt_version"] == gate.prompt_version
              and event["status"] == "success", "Adaptive pilot event differs from the replay.")
        if stage == "p0_semantic_review" and adaptive._wire_key(gate, stage, messages, schema) != event["base_key"]:
            schema = adaptive._typed_schema(schema)
        high = copy(gate)
        high.max_output_tokens = adaptive.EXPANDED
        check(adaptive._wire_key(gate, stage, messages, schema) == event["base_key"]
              and adaptive._wire_key(high, stage, messages, schema) == event["expanded_key"], "Adaptive wire keys changed.")
        selected = event["selected_cap"]
        check(selected in (adaptive.BASE, adaptive.EXPANDED), "Unknown adaptive cap.")
        groups = {adaptive.BASE: [], adaptive.EXPANDED: []}
        costs = {False: Decimal(0), True: Decimal(0)}
        for r in event["receipts"]:
            receipt = self.db.execute("SELECT a.*, f.reason AS finish FROM attempts a LEFT JOIN adaptive_finish f "
                                      "ON a.id=f.id WHERE a.id=?", (r["id"],)).fetchone()
            check(receipt is not None, "Missing adaptive ledger receipt.")
            actual = dict(receipt)
            cap = r["cap"]
            check(cap in groups and actual["cache_key"] == event["base_key" if cap == adaptive.BASE else "expanded_key"]
                  and actual["stage"] == stage and actual["billed"] is not None
                  and all(actual[k] == r[k] for k in ("id", "cache_key", "state", "reserve", "charge", "billed", "input_tokens",
                                                        "output_tokens", "reasoning_tokens", "finish")), "Adaptive receipt lineage mismatch.")
            price = json.loads(actual["price"])
            check(price["model"] == gate.model and price["endpoint"] == gate.provider and price["source_hash"] == gate.source_hash
                  and price["tier"] == gate.tier and price["prompt_version"] == gate.prompt_version and price["max_output_tokens"] == cap,
                  "Adaptive receipt pricing provenance mismatch.")
            amount = Decimal(actual["billed"])
            costs[r["owned"]] += amount
            if actual["id"] not in self.seen:
                self.cost += amount
                self.seen.add(actual["id"])
            if r["owned"]:
                self.owned.add(actual["id"])
            groups[cap].append(actual)
        check(costs[True] == Decimal(event["incremental_billed_usd"]) and costs[False] == Decimal(event["historical_billed_usd"]),
              "Adaptive historical or incremental costs differ.")
        if selected == adaptive.EXPANDED:
            check(adaptive._eligible(groups[adaptive.BASE], gate) and len(groups[adaptive.EXPANDED]) == 1
                  and groups[adaptive.BASE][0]["id"] == event["prior_receipt_id"]
                  and groups[adaptive.EXPANDED][0]["id"] == event["expanded_receipt_id"], "Unqualified pilot cap escalation.")
        success = [r for r in groups[selected] if r["state"] == "success" and json.loads(r["result"]) == reply]
        check(success and event["cache_hit"] == (success[-1]["id"] not in self.owned), "Pilot reply or cache ownership mismatch.")
        if event["cache_hit"]:
            self.hits.append((success[-1]["cache_key"], stage))

    def __call__(self, stage, messages, schema):
        reply = super().__call__(stage, messages, schema)
        if self.events is not None:
            try:
                self.verify_event(stage, messages, schema, reply)
            except Exception:
                self.error = ValueError("Adaptive pilot replay or billed receipt lineage differs.")
                raise self.error
            return reply
        gate = self.gate
        salt = json.dumps(["pilon-openrouter-v1", stage, gate.source_hash, gate.prompt_version, gate.tier],
                          separators=(",", ":"), ensure_ascii=False).encode()
        key = hashlib.sha256(salt + b"\0" + gate._request_body(messages, schema)).hexdigest()
        self.keys.append((key, stage))
        rows = self.db.execute("SELECT billed,price,result,input_tokens,output_tokens FROM attempts "
                               "WHERE cache_key=? AND stage=? AND state='success'", (key, stage))
        costs = []
        for billed, price, recorded, inp, out in rows:
            p = json.loads(price)
            if (billed is not None and type(inp) is int and type(out) is int and json.loads(recorded) == reply and
                p["model"] == gate.model and p["endpoint"] == gate.provider and p["max_output_tokens"] == gate.max_output_tokens
                and p["tier"] == gate.tier and p["prompt_version"] == gate.prompt_version and p["source_hash"] == gate.source_hash):
                costs.append(Decimal(billed))
        if not costs:
            self.error = ValueError("No matching successful, billed ledger receipt for pilot reply.")
            raise self.error
        self.cost += max(costs)  # conservative when several identical billed calls returned the same answer
        return reply


def calibrate(plans, pilot_paths, dev_root, ledger_path, frozen):
    paid = {a for a in plans if a != "B0"}
    check(len(pilot_paths) == len(paid), "Provide one completed 30-case --pilot-run for every paid arm.")
    if not paid:
        return {}, {}
    protocol = load(manifest.PROTOCOL)
    dev_specs = {d: frozen["domains"][d]["dev"] for d in DOMAINS}
    dev = visible_data(dev_root or manifest.DEV, dev_specs, exact=dev_root is not None)
    ledger = campaign.RunLedger(ledger_path, 7)
    receipts = {r["id"]: r for r in ledger.receipts()}
    calibrated, pilot_cases = {}, {}
    with closing(sqlite3.connect(ledger_path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for root in pilot_paths:
            meta = load(root / "run.json")
            cfg = meta["config"]
            arm = cfg["arm"]
            check(arm in paid and arm not in calibrated and meta["status"] == "complete", "Wrong or incomplete paid pilot.")
            plan = plans[arm]
            check(cfg["scope"] == cfg["phase"] == "pilot" and cfg["split"] == "dev" and not cfg["replicate"]
                  and all(cfg[k] == plan[k] for k in ("regime", "model", "provider", "tier", "max_output_tokens"))
                  and meta["config_sha256"] == manifest.identity(cfg) and meta["manifest_sha256"] == plan["corpus_sha256"]
                  and meta["protocol_sha256"] == plan["protocol_sha256"] and meta["code_sha256"] == plan["campaign_code_sha256"]
                  and manifest.identity(meta["code"]) == meta["code_sha256"]
                  and manifest.digest(root / "scored.json") == meta["scored_sha256"], "Pilot configuration or provenance mismatch.")
            adaptive = bool(plan.get("adaptive_sha256"))
            check(adaptive == bool(meta.get("adaptive_policy_sha256")), "Selection and pilot use different completion policies.")
            events = []
            if adaptive:
                from .resumable_pilot import verify_sidecar
                verified = verify_sidecar(root)
                check(verified["implementation_sha256"] == plan["adaptive_sha256"], "Adaptive pilot implementation differs.")
                events = load(root / "adaptive-policy.json")["events"]
                check(len(events) == 30, "Adaptive pilot requires 30 complete inference events.")
            measured = {}
            for d, (model, rows, docs) in dev.items():
                raw_path = root / (d + ".raw.json")
                check(manifest.digest(raw_path) == meta["raw_sha256"][d], "Pilot packet checksum mismatch.")
                raw = load(raw_path)
                sample = campaign.select_requests(rows, d, "pilot", protocol)
                ids = [r["id"] for r in sample]
                src = source_id(d, frozen, dev_specs[d])
                check(len(ids) == 10 and raw["case_ids"] == ids and raw["domain"] == d and raw["source_sha256"] == src,
                      "Pilot did not run the frozen 10-case domain sample.")
                domain_events = [e for e in events if e["source_sha256"] == src] if adaptive else None
                check(not adaptive or len(domain_events) == len(raw["replies"]) == 10, "Incomplete adaptive pilot domain.")
                audit = PilotAudit(raw["replies"], gateway(ledger, plan, src, "warm"), db, domain_events)
                packet = run_variant(arm, model=model, requests=sample, products=docs, regime="common", chat=audit)
                audit.verify_complete()
                complete(packet, ids, arm, raw["replies"])
                check(manifest.identity(packet) == manifest.identity(raw["prediction"]), "Recorded pilot replay differs.")
                bills, hits = raw["billing"]["receipts"], raw["billing"]["cache_hits"]
                check(all(receipts.get(r["id"]) == r and (adaptive or r["state"] == "success") and r["billed"] is not None for r in bills)
                      and len({r["id"] for r in bills}) == len(bills), "Pilot receipt differs from the central ledger.")
                if adaptive:
                    check(audit.owned == {r["id"] for r in bills} and Counter(audit.hits) ==
                          Counter((r["cache_key"], r["stage"]) for r in hits), "Adaptive ownership differs from raw pilot billing.")
                else:
                    check(Counter(audit.keys) == Counter((r["cache_key"], r["stage"]) for r in bills + hits),
                          "Pilot billing does not cover its inference calls.")
                billing, usage = campaign.accounting(bills, hits)
                check(billing == raw["billing"] and usage == raw["usage"] and audit.cost > 0, "Unverified pilot usage or cost.")
                measured[d] = str(audit.cost)
                pilot_cases[d] = ids
            calibrated[arm] = measured
    return calibrated, pilot_cases


def run_id(data, plans, frozen, split, cache_mode, ledger):
    case_ids = {d: [r["id"] for r in rows] for d, (_, rows, _) in data.items()}
    return dict(split=split, case_ids=case_ids, case_set_sha256=manifest.identity(case_ids),
                selections={a: manifest.identity(p) for a, p in plans.items()}, cache_mode=cache_mode,
                ledger=str(ledger) if ledger else None, corpus_sha256=manifest.digest(manifest.MANIFEST),
                protocol_sha256=frozen["protocol_sha256"])


def replay_attempt(attempt, arm, sources):
    model, rows, docs = sources
    ids = [r["id"] for r in rows]
    check(attempt["arm"] == arm and attempt["case_ids"] == ids, "Saved attempt case set or arm differs.")
    tape = StudyTape(entries=attempt["replies"], events=attempt.get("adaptive_events", []))
    packet = run_variant(arm, model=model, requests=rows, products=docs, regime="common", chat=tape if arm != "B0" else None)
    tape.verify_complete()
    complete(packet, ids, arm, attempt["replies"])
    check(manifest.identity(packet) == manifest.identity(attempt["prediction"]), "Saved predictions do not replay.")
    return packet


def perform(directory, arm, domain, sources, plan, src, ledger_path, mode):
    ledger_type = campaign.RunLedger
    if plan.get("adaptive_sha256"):
        from .resumable_pilot import GuardedRunLedger
        ledger_type = GuardedRunLedger
    ledger = ledger_type(ledger_path, 7) if arm != "B0" else None
    events = []
    model, rows, docs = sources
    def observe(event):
        events.append(event)
        if len(events) % 10 == 0 or event["status"] == "failed":
            print(f"{arm} {domain}: {len(events)}/{len(rows)} inference outcomes recorded.", flush=True)
    tape = StudyTape(gateway=gateway(ledger, plan, src, mode, audit=observe) if ledger else None, events=events)
    path = directory / "attempts" / (domain + "-" + uuid4().hex + ".json")
    started, cpu = time.perf_counter(), time.process_time()
    attempt = dict(arm=arm, domain=domain, source_sha256=src, case_ids=[r["id"] for r in rows])
    try:
        attempt["prediction"] = run_variant(arm, model=model, requests=rows, products=docs, regime="common",
                                            chat=tape if ledger else None)
        tape.verify_complete()
        replay_attempt(dict(attempt, replies=tape.entries, adaptive_events=events), arm, sources)
        attempt["status"] = "complete"
    except Exception as exc:
        attempt.update(status="failed", failure_type=type(exc).__name__)
        raise
    finally:
        billing, usage = campaign.accounting(ledger.owned_receipts() if ledger else [], ledger.hits if ledger else [])
        attempt.update(replies=tape.entries, adaptive_events=events, billing=billing, usage=usage, wall_seconds=time.perf_counter()-started,
                       cpu_seconds=time.process_time()-cpu)
        write(path, attempt, exclusive=True)
    return path, attempt


def execute(args, frozen, specs, data, plans, calibrated, ledger):
    folder = args.out.absolute()
    if args.resume:
        check(args.cache_mode == "warm" and (folder / "study.json").is_file(), "Resume requires an existing warm study.")
    else:
        folder.mkdir(parents=True, exist_ok=False)
    binding = run_id(data, plans, frozen, args.split, args.cache_mode, ledger)
    lock_context = dict(split="test" if args.split == "heldout" else "dev", case_set_sha256=binding["case_set_sha256"],
                        visible_sha256={d: {n: spec["hashes"][n] for n in VISIBLE} for d, spec in specs.items()})
    with closing(sqlite3.connect(folder / "execution.sqlite3", timeout=0, isolation_level=None)) as lock:
        lock.execute("BEGIN IMMEDIATE")  # exclusive writer to this output; automatically released on crash
        state_path = folder / "study.json"
        state = load(state_path) if args.resume else dict(binding=binding, completed={}, state="started")
        check(state["binding"] == binding, "Cannot resume with different cases, arm settings, ledger or cache mode.")
        done = state["completed"]
        estimates = {a: {d: float(Decimal(v) * QUOTAS[args.split] / 10) for d, v in values.items()
                         if d not in done.get(a, {})} for a, values in calibrated.items()}
        remaining = campaign.RunLedger(ledger, 7).report() if ledger else {}
        projection = sum((Decimal(str(v)) for domains in estimates.values() for v in domains.values()), Decimal(0))
        state["forecast"] = dict(usd_by_unfinished_domain=estimates, projected_usd=float(projection),
                                 basis="Per-domain pilot inference USD times full-domain/pilot case count. No credit for partial caches.",
                                 available_usd=remaining.get("remaining_usd"), committed_usd=remaining.get("committed_usd"))
        write(state_path, state)
        if ledger:
            check(not remaining["halted"] and not remaining["unknown_cost_calls"]
                  and projection <= Decimal(str(remaining["remaining_usd"])), "Unreconciled or insufficient campaign budget for the cohort forecast.")
        try:
            with (campaign.credentials(args.env_file) if ledger else nullcontext()):
                for arm, plan in plans.items():
                    dest = folder / arm
                    selection = dict(plan, **lock_context)
                    sel = dest / "selection.json"
                    if sel.exists():
                        check(load(sel) == selection, "Saved selection changed.")
                    else:
                        write(sel, selection, exclusive=True)
                    for d in DOMAINS:
                        src = source_id(d, frozen, specs[d])
                        entry = done.setdefault(arm, {}).get(d)
                        if entry:
                            path = dest / "attempts" / entry["file"]
                            check(path.parent == dest / "attempts" and path.name == entry["file"]
                                  and manifest.digest(path) == entry["sha256"], "Saved attempt checksum mismatch.")
                            attempt = load(path)
                            check(attempt["status"] == "complete" and attempt["domain"] == d and attempt["source_sha256"] == src,
                                  "Saved domain attempt failed provenance validation.")
                            packet = replay_attempt(attempt, arm, data[d])
                        else:
                            path, attempt = perform(dest, arm, d, data[d], plan, src, ledger, args.cache_mode)
                            packet = attempt["prediction"]
                            done[arm][d] = dict(file=path.name, sha256=manifest.digest(path))
                        canonical = dict(packet, case_ids=binding["case_ids"][d], split=args.split, domain=d,
                                         source_sha256=src, case_set_sha256=binding["case_set_sha256"])
                        target = dest / (d + ".json")
                        if target.exists():
                            check(load(target) == canonical, "Saved domain predictions changed.")
                        else:
                            write(target, canonical, exclusive=True)
                        write(state_path, state)
                # Do not release any arm until the complete paired cohort has replayed.
                for arm in plans:
                    dest = folder / arm
                    locked = dest / "predictions.lock.json"
                    if not locked.exists():
                        custody.lock_predictions(dest, dest / "selection.json")
                    snapshot = load(locked)
                    check(snapshot["corpus_sha256"] == binding["corpus_sha256"] and snapshot["selection"] == dict(plans[arm], **lock_context)
                          and snapshot["selection_sha256"] == manifest.digest(dest / "selection.json")
                          and snapshot["predictions_sha256"] == {d: manifest.digest(dest / (d + ".json")) for d in DOMAINS},
                          "Custody lock differs from the frozen selection or predictions.")
            state["state"] = "locked"
            state["locks"] = {a: manifest.digest(folder / a / "predictions.lock.json") for a in plans}
            state.pop("failure_type", None)
        except Exception as exc:
            state.update(state="failed", failure_type=type(exc).__name__)
            raise
        finally:
            write(state_path, state)
    return dict(state="locked", out=str(folder), cases_per_arm=sum(map(len, binding["case_ids"].values())),
                arms=list(plans), case_set_sha256=binding["case_set_sha256"], locks=state["locks"])


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="cmd", required=True)
    export = subs.add_parser("export-dev", help="Copy only frozen visible development files into a clean directory.")
    export.add_argument("--out", type=Path, required=True)
    sel = subs.add_parser("select", help="Freeze arm settings with a measured development reference before prediction.")
    sel.add_argument("--arm", choices=campaign.ARMS, required=True)
    sel.add_argument("--dev-report", type=Path, required=True)
    sel.add_argument("--out", type=Path, required=True)
    sel.add_argument("--model")
    sel.add_argument("--provider")
    sel.add_argument("--max-output-tokens", type=int, default=4096)
    sel.add_argument("--adaptive", action="store_true", help="Pin the resumable 4096/12288 single-escalation pilot policy.")
    sel.add_argument("--reference-inputs", type=Path, help="Visible development export for checking report case IDs.")
    plan = subs.add_parser("plan", help="Show the full paired design; optionally verify public export and pilot forecast.")
    plan.add_argument("--arm", choices=campaign.ARMS, action="append")
    pred = subs.add_parser("predict", help="Run the full visible cohort and lock complete predictions without scoring.")
    for cmd in (pred, plan):
        cmd.add_argument("--split", choices=tuple(QUOTAS), required=True)
        cmd.add_argument("--inputs", type=Path, required=cmd is pred)
        cmd.add_argument("--selection", type=Path, action="append", required=cmd is pred)
        cmd.add_argument("--dev-report", type=Path, action="append", default=[], help="Relocated frozen report used by selection.")
        cmd.add_argument("--pilot-run", type=Path, action="append", default=[])
        cmd.add_argument("--pilot-dev-inputs", type=Path, help="Clean public development export for offline pilot verification.")
        cmd.add_argument("--ledger", type=Path, help="Absolute path to the same existing campaign ledger used by paid pilots.")
    pred.add_argument("--out", type=Path, required=True)
    pred.add_argument("--cache-mode", choices=("warm", "cold"), default="cold")
    pred.add_argument("--resume", action="store_true", help="Recheck saved work in an existing --cache-mode warm output.")
    pred.add_argument("--execute", action="store_true", help="Authorize external inference for the calibrated cohort.")
    pred.add_argument("--env-file", type=Path)
    return p


def action(args):
    if args.cmd == "select":
        return select(args)
    if args.cmd == "export-dev":
        _, domains = frozen_cohort("dev")
        args.out.mkdir(parents=True, exist_ok=False)
        for d, spec in domains.items():
            (args.out / d).mkdir()
            for f in VISIBLE:
                (args.out / d / f).write_bytes(public_bytes(manifest.DEV / d / f, spec["hashes"][f]))
        return dict(visible_export=str(args.out.resolve()))
    frozen, domains = frozen_cohort(args.split)
    plans = selections(args.selection or [], args.split, args.dev_report)
    if args.cmd == "plan":
        check(not (plans and args.arm), "Plan using either selections or arm names.")
    arms = list(plans) or (args.arm or list(campaign.ARMS))
    check(len(arms) == len(set(arms)), "Duplicate arm.")
    paid = any(a != "B0" for a in arms)
    if args.cmd == "predict" and paid:
        check(args.execute, "Paid full predictions require --execute and verified paid pilots.")
        check(not any(p.get("adaptive_sha256") for p in plans.values()) or args.cache_mode == "warm",
              "Adaptive comparisons require the same explicit --cache-mode warm as their pilots.")
    ledger, calibrated = None, {}
    if args.cmd == "predict" and paid or args.pilot_run:
        check(plans, "Pilot verification requires the selected arms.")
        ledger = durable_ledger(args.ledger) if paid else None
        calibrated, _ = calibrate(plans, args.pilot_run, args.pilot_dev_inputs, ledger, frozen)
    data = visible_data(args.inputs, domains, exact=True) if args.inputs is not None else None
    if args.cmd == "plan":
        counts = {d: spec["counts"]["requests"] for d, spec in domains.items()}
        ids = {d: [r["id"] for r in rows] for d, (_, rows, _) in data.items()} if data is not None else None
        costs = {a: sum(Decimal(v) * counts[d] / 10 for d, v in ds.items()) for a, ds in calibrated.items()}
        available = campaign.RunLedger(ledger, 7).report()["remaining_usd"] if ledger else None
        return dict(split=args.split, arms=arms, cases_per_domain=counts, cases_per_arm=sum(counts.values()),
                    paired=len(arms) > 1, same_frozen_cohort=True, visible_export_verified=data is not None,
                    case_set_sha256=manifest.identity(ids) if ids is not None else None,
                    corpus_sha256=manifest.digest(manifest.MANIFEST), protocol_sha256=frozen["protocol_sha256"],
                    projected_usd_by_arm={a: float(costs[a]) if a in costs else 0 if a == "B0" else None for a in arms},
                    remaining_shared_usd=available, provider_calls=0)
    return execute(args, frozen, domains, data, plans, calibrated, ledger)


def main(argv=None):
    try:
        result = action(parser().parse_args(argv))
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, RuntimeError, sqlite3.Error) as exc:
        print("Full study failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
