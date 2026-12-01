"""Prepare or run the paired 300-case development study after a Windows B1/P0 pilot."""
import argparse
import json
import os
from pathlib import Path
from shutil import copyfile
from uuid import uuid4

from . import campaign, full_dev_score, full_study
from .authoring import load


def previous_attempts(pilot, work):
    """Keep the original study and attribute its paid attempts once in the new report."""
    original = pilot / "development" / "predictions"
    if not (original / "study.json").is_file():
        return []
    state = load(original / "study.json")
    check = full_study.check
    binding = state["binding"]
    check(state["state"] in ("failed", "locked") and binding["split"] == "dev"
          and binding["cache_mode"] == "warm" and Path(binding["ledger"]).samefile(campaign.CAMPAIGN_LEDGER),
          "Prior development history does not identify a stopped or locked warm run on the same ledger.")
    verified = {r["id"]: r for r in campaign.RunLedger(campaign.CAMPAIGN_LEDGER, 7).receipts()}
    frozen, domains = full_study.frozen_cohort("dev")
    visible = full_study.visible_data(work / "visible", domains, exact=True)
    check(binding["corpus_sha256"] == campaign.manifest.digest(campaign.manifest.MANIFEST)
          and binding["protocol_sha256"] == frozen["protocol_sha256"], "Prior study used another corpus or protocol.")
    sources = []
    for arm in ("B1", "P0"):
        old = load(original.parent / (arm + ".selection.json"))
        new = load(work / (arm + ".selection.json"))
        check(campaign.manifest.identity(old) == binding["selections"][arm] and
              all(old[k] == new[k] for k in ("settings_sha256", "campaign_code_sha256", "dev_report_sha256")),
              "Prior inference settings differ from this study.")
        for path in sorted((original / arm / "attempts").glob("*.json")):
            data = load(path)
            domain = data["domain"]
            ids = [row["id"] for row in visible[domain][1]]
            check(data["arm"] == arm and path.name.startswith(domain + "-") and data["case_ids"] == binding["case_ids"][domain] == ids
                  and data["source_sha256"] == full_study.source_id(domain, frozen, domains[domain])
                  and all(verified.get(r["id"]) == r for r in data["billing"]["receipts"]), "Unverified previous development costs.")
            sources.append((arm, path))
    snapshot = {arm + "/" + p.name: campaign.manifest.digest(p) for arm, p in sources}
    path = work / "prior-history.json"
    if path.exists():
        check(load(path) == snapshot, "Prior paid history changed since preparation.")
    else:
        full_study.write(path, snapshot, exclusive=True)
    return sources


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, help="Completed B1/P0 pilot directory.")
    parser.add_argument("--execute", action="store_true", help="Run the paid development study.")
    args = parser.parse_args(argv)
    if args.pilot is None:
        pilots = sorted(p.parent.parent for p in (campaign.RUNTIME / "pilots").glob("*/report/report.json"))
        if len(pilots) != 1:
            parser.error("Choose a completed pilot with --pilot.")
        pilot = pilots[0]
    else:
        pilot = args.pilot.resolve()
    report = pilot / "report" / "report.json"
    prior = pilot / "development"
    if args.execute and (prior / "predictions/study.json").is_file() and load(prior / "predictions/study.json")["state"] == "locked":
        saved_report = prior / "evaluation/report.html"
        if saved_report.is_file():
            print(saved_report.resolve())
            return 0
        parser.error("The original predictions are locked; use their original runner revision to evaluate them.")
    work = pilot / "development-v2"
    visible = work / "visible"
    if not visible.exists():
        full_study.action(full_study.parser().parse_args(["export-dev", "--out", str(visible)]))
    common = ["--split", "dev", "--inputs", str(visible)]
    for arm in ("B0", "B1", "P0"):
        select = work / (arm + ".selection.json")
        reference = campaign.manifest.ROOT / "experiments/results/b0-dev/report.json" if arm == "B0" else report
        if not select.exists():
            opts = ["select", "--arm", arm, "--dev-report", str(reference), "--out", str(select)]
            if arm != "B0":
                cfg = load(pilot / arm / "run.json")["config"]
                opts += ["--model", cfg["model"], "--provider", cfg["provider"],
                         "--max-output-tokens", str(cfg["max_output_tokens"]), "--adaptive"]
            full_study.action(full_study.parser().parse_args(opts))
        common.extend(["--selection", str(select), "--dev-report", str(reference)])
        if arm != "B0":
            common.extend(["--pilot-run", str(pilot / arm)])
    history = previous_attempts(pilot, work)
    if not args.execute:
        result = full_study.action(full_study.parser().parse_args(["plan", *common]))
        print(json.dumps(result, indent=2))
        return 0
    study = work / "predictions"
    print("Running 300 development cases per arm (B0, B1, P0). Shared USD 7 ledger.", flush=True)
    opts = ["predict", *common, "--out", str(study), "--cache-mode", "warm", "--execute",
            "--env-file", str(campaign.manifest.ROOT / ".env")]
    if (study / "study.json").is_file():
        opts.append("--resume")
    if full_study.main(opts):
        return 1
    expected_history = load(work / "prior-history.json") if history else {}
    for arm, source in history:
        target = study / arm / "attempts" / source.name
        expected = expected_history[arm + "/" + source.name]
        full_study.check(campaign.manifest.digest(source) == expected, "Prior paid history changed during inference.")
        if not target.exists():
            temporary = target.with_name(target.name + "." + uuid4().hex)
            copyfile(source, temporary)
            full_study.check(campaign.manifest.digest(temporary) == expected, "Prior attempt copy is incomplete.")
            os.replace(temporary, target)
        full_study.check(campaign.manifest.digest(target) == expected, "Prior development attempt copy differs.")
    dest = work / "evaluation"
    if (dest / "report.html").is_file():
        print((dest / "report.html").resolve())
        return 0
    return full_dev_score.main(["--study", str(study), "--out", str(dest)])


if __name__ == "__main__":
    raise SystemExit(main())
