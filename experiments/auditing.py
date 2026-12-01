"""Prepare blind surface-annotation packets, and measure independent agreement.

Repeated clauses reuse the same annotation with the same visible family schema.
Writers' intentions, oracle labels, product assignments and system predictions
are excluded from the review packet. Silver responses stay separately identified.
"""
from collections import Counter

from .authoring import load, save, token
from .corpus import DOMAINS, read_lines


def build_packet(dev, evaluator):
    cards, sources, families = {}, {}, {}
    for domain in DOMAINS:
        for root in (dev, evaluator / "test"):
            directory = root / domain
            model = load(directory / "model.json")
            for f, label in model["category_labels"].items():
                family = domain + "/" + f
                families[family] = dict(label=label, facets=[
                    {k: a[k] for k in ("key", "label", "values")} for a in model["facets"] if f in a["scopes"]])
            for row in read_lines(directory / "requests.jsonl"):
                family = domain + "/" + row["family"]
                label = families[family]["label"]
                text = row["text"]
                for prefix in (label + " — ", label + ": ", label + " : "):
                    if text.startswith(prefix):
                        text = text[len(prefix):]
                        break
                else:
                    for suffix in (" (" + label + ")", " | " + label):
                        if text.endswith(suffix):
                            text = text[:-len(suffix)]
                            break
                ids = []
                for part in text.split(";"):
                    part = part.strip()
                    cid = token("audit", family, part)
                    cards[cid] = {"family": family, "text": part}
                    ids.append(cid)
                sources[row["id"]] = ids
        for s in load(evaluator / "silver" / (domain + ".json")):
            cards[s["id"]] = {"family": domain + "/unspecified", "text": s["text"]}
    return {"families": families, "cards": dict(sorted(cards.items()))}, sources


def agreement(left, right, ids):
    comparable = [i for i in ids if i in left and i in right]
    same = sum(left[i]["kind"] == right[i]["kind"] for i in comparable)
    if not comparable:
        return dict(total=len(ids), paired=0, agreement=None, kappa=None)
    n = len(comparable)
    a = Counter(left[i]["kind"] for i in comparable)
    b = Counter(right[i]["kind"] for i in comparable)
    expected = sum(a[k] * b[k] for k in a) / n**2
    observed = same / n
    return dict(total=len(ids), paired=n, equal_kind=same, agreement=observed,
                kappa=(observed - expected) / (1 - expected) if expected < 1 else None)


def prepare(dev, evaluator, out):
    packet, links = build_packet(dev, evaluator)
    save(out / "packet.json", packet)
    save(evaluator / "audit-source-index.json", links)


def _signature(vote):
    return tuple(str(vote.get(k, "")).casefold().strip() for k in ("kind", "key", "value"))


def prepare_disputes(packet, left, right, path):
    if set(packet["cards"]) != set(left) or set(left) != set(right):
        raise ValueError("Both audit rounds must independently cover every card")
    disputes = {}
    for cid, card in packet["cards"].items():
        a, b = left[cid], right[cid]
        if (_signature(a) != _signature(b) or (cid.startswith("s-") and a.get("other") != b.get("other"))):
            votes = [a, b] if token("order", cid)[0] < "8" else [b, a]
            disputes[cid] = dict(**card, proposed=votes)
    save(path, {"families": packet["families"], "cases": disputes})
    return len(disputes)
