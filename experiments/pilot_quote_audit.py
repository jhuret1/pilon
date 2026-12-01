"""Replay the exploratory P0 quote-position diagnostic on recorded development replies."""
import argparse
import json
from collections import Counter

from . import campaign, full_study
from .resumable_pilot import verify_sidecar
from pilon import model_review


def audit(full_dev=False):
    results = campaign.manifest.ROOT / "experiments" / "results"
    if full_dev:
        study = results / "full-dev" / "predictions"
        root = study / "P0"
        state = campaign.load(study / "study.json")
        campaign._check(state["state"] == "locked" and state["binding"]["split"] == "dev"
                        and state["locks"]["P0"] == campaign.manifest.digest(root / "predictions.lock.json"),
                        "Expected locked development predictions for P0.")
        lock = campaign.load(root / "predictions.lock.json")
    else:
        root = results / "pilot-dev" / "P0"
        verify_sidecar(root)
        campaign.replay(root)
    protocol = campaign.load(campaign.manifest.PROTOCOL)
    counts = Counter()
    scores = {"opportunities": Counter(), "assignments": Counter()}
    cases = 0
    for domain in campaign.DOMAINS:
        model, requests, products = campaign.sources(domain, "dev" if full_dev else "pilot", protocol)
        cases += len(requests)
        if full_dev:
            entry = state["completed"]["P0"][domain]
            path = root / "attempts" / entry["file"]
            campaign._check(path.name == entry["file"] and campaign.manifest.digest(path) == entry["sha256"],
                            "Raw P0 development attempt changed.")
            raw = campaign.load(path)
            original = full_study.replay_attempt(raw, "P0", (model, requests, products))
            prediction = root / (domain + ".json")
            locked = campaign.load(prediction)
            campaign._check(campaign.manifest.digest(prediction) == lock["predictions_sha256"][domain]
                            and all(locked[k] == v for k, v in original.items()), "Locked P0 prediction changed.")
        else:
            raw = campaign.load(root / (domain + ".raw.json"))
        records = {record["id"]: record for record in requests}
        tape = full_study.StudyTape(entries=raw["replies"], events=raw.get("adaptive_events", []))

        def locate_quotes(stage, messages, schema):
            answer = tape(stage, messages, schema)
            record = records[answer["record_id"]]
            source = record["text"]
            for item in answer["criteria"]:
                counts["criteria"] += 1
                quote = item["quote"]
                start, end = item["start"], item["end"]
                if 0 <= start < end <= len(source) and source[start:end] == quote:
                    counts["original_exact_offsets"] += 1
                first = source.find(quote)
                if quote and first >= 0 and source.find(quote, first + 1) == -1:
                    counts["unique_verbatim_quotes"] += 1
                    item.update(start=first, end=first + len(quote))
            _, rejected = model_review.validate_response(model, record, answer)
            counts["criteria_accepted_after_localization"] += len(answer["criteria"]) - rejected
            return answer

        packet = campaign.run_variant("P0", model=model, requests=requests, products=products, chat=locate_quotes)
        tape.verify_complete()
        metrics = campaign.evaluate(domain, packet, requests, products, protocol)
        for key, tally in scores.items():
            score = metrics[key]["overall"] if key == "opportunities" else metrics[key]
            tally.update({k: score[k] for k in ("tp", "fp", "fn", "predicted", "support")})
    return {"phase": "exploratory-development-replay", "cases": cases,
            "counts": dict(counts), "scores_after_localization": scores}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-dev", action="store_true", help="Replay P0 on the 300 archived development requests.")
    print(json.dumps(audit(parser.parse_args().full_dev), indent=2))
