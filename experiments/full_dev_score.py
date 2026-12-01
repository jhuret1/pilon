"""Evaluator-only scoring of completed, locked full development predictions."""
import argparse
from pathlib import Path
import sys

from . import campaign, full_study, manifest
from .authoring import load
from .corpus import DOMAINS
from .reporting import export_report


def evaluate(study, out):
    state = load(study / "study.json")
    binding = state["binding"]
    check = full_study.check
    check(state["state"] == "locked" and binding["split"] == "dev", "Expected a locked full development study.")
    frozen, domains = full_study.frozen_cohort("dev")
    check(binding["corpus_sha256"] == manifest.digest(manifest.MANIFEST)
          and binding["protocol_sha256"] == frozen["protocol_sha256"] and set(state["locks"]) == set(binding["selections"]),
          "Frozen study provenance differs.")
    data = full_study.visible_data(manifest.DEV, domains, exact=False)
    ids = {d: [r["id"] for r in data[d][1]] for d in DOMAINS}
    visible = {d: {n: spec["hashes"][n] for n in manifest.VISIBLE} for d, spec in domains.items()}
    check(ids == binding["case_ids"] and manifest.identity(ids) == binding["case_set_sha256"], "Wrong development case set.")
    packets = []
    for arm, expected_digest in state["locks"].items():
        check(arm in campaign.ARMS, "Unknown locked arm.")
        root = study / arm
        path = root / "predictions.lock.json"
        check(manifest.digest(path) == expected_digest, "Prediction lock checksum mismatch.")
        lock = load(path)
        sel = lock["selection"]
        check(sel["split"] == "dev" and sel["variant"] == arm and sel["visible_sha256"] == visible
              and sel["case_set_sha256"] == binding["case_set_sha256"] and lock["corpus_sha256"] == binding["corpus_sha256"]
              and load(root / "selection.json") == sel and manifest.digest(root / "selection.json") == lock["selection_sha256"],
              "Development lock differs from the frozen source, split, or selection.")
        prior = {k: v for k, v in sel.items() if k not in ("split", "visible_sha256", "case_set_sha256")}
        check(manifest.identity(prior) == binding["selections"][arm] and manifest.identity(sel["settings"]) == sel["settings_sha256"]
              and sel["campaign_code_sha256"] == manifest.identity(campaign.code_hashes())
              and sel["full_study_sha256"] == manifest.digest(Path(full_study.__file__)), "Prediction code or settings changed.")
        for d in DOMAINS:
            path = root / (d + ".json")
            check(manifest.digest(path) == lock["predictions_sha256"][d], "Changed locked domain prediction.")
            entry = state["completed"][arm][d]
            raw = root / "attempts" / entry["file"]
            check(raw.name == entry["file"] and manifest.digest(raw) == entry["sha256"], "Changed raw development attempt.")
            attempt = load(raw)
            check(attempt["domain"] == d and attempt["status"] == "complete", "Incomplete raw development attempt.")
            packet = full_study.replay_attempt(attempt, arm, data[d])
            source = full_study.source_id(d, frozen, domains[d])
            check(attempt["source_sha256"] == source and load(path) ==
                  dict(packet, case_ids=ids[d], split="dev", domain=d, source_sha256=source,
                       case_set_sha256=binding["case_set_sha256"]), "Development prediction differs from its replay.")
            # Include charged attempts from failed invocation(s) of the same output study.
            history = [load(p) for p in sorted((root / "attempts").glob(d + "-*.json"))]
            bills = [r for h in history for r in h["billing"]["receipts"]]
            hits = [r for h in history for r in h["billing"]["cache_hits"]]
            check(len(bills) == len({r["id"] for r in bills}), "Duplicate billed receipt in study history.")
            billing, usage = campaign.accounting(bills, hits)
            packets.append((d, packet, dict(variant=arm, domain=d, split="dev", phase="dev", regime="common",
                cache_mode=binding["cache_mode"], replicate="", case_ids=ids[d], replay_verified=True, billing=billing,
                usage=usage, stats=dict(wall_seconds=sum(h["wall_seconds"] for h in history),
                cpu_seconds=sum(h["cpu_seconds"] for h in history), attempts_including_restarts=len(history)),
                protocol_sha256=binding["protocol_sha256"], code_sha256=sel["campaign_code_sha256"],
                settings_sha256=sel["settings_sha256"], selection_sha256=lock["selection_sha256"],
                case_set_sha256=binding["case_set_sha256"], lock_sha256=expected_digest)))
    # Open only the public development evaluator after every arm, case and replay has been validated.
    manifest.verify()
    protocol = load(manifest.PROTOCOL)
    records = []
    for domain, packet, record in packets:
        _, requests, products = data[domain]
        record["metrics"] = campaign.evaluate(domain, packet, requests, products, protocol)
        records.append(record)
    out.mkdir(parents=True, exist_ok=False)
    full_study.write(out / "scored.json", records, exclusive=True)
    return export_report(records, out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--study", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        paths = evaluate(args.study, args.out)
        print(paths["html"].resolve())
        return 0
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        print("Development evaluation failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
