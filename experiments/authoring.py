"""Prepare filtered briefs for a writer with no access to the prediction system."""
import hashlib
import json
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def token(*parts):
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def intent_cards(blueprint):
    cards = []
    for family in blueprint["families"]:
        for attr in family["attributes"]:
            for value in attr["values"]:
                cards.append({
                    "id": token(blueprint["domain"], family["id"], attr["key"], value),
                    "product": family["label"],
                    "intent": attr["request_phrases"][value][0],
                })
    return sorted(cards, key=lambda row: row["id"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("brief", type=Path)
    args = parser.parse_args()
    save(args.brief, intent_cards(load(args.design)))
