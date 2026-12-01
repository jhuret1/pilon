"""Reconcile blind annotations with intent authorship using only custodian inputs."""
from collections import Counter

from .auditing import agreement
from .authoring import load, save, token
from .corpus import DOMAINS


def summarize(runtime, out):
    private = runtime / "study-evaluator"
    packet = load(runtime / "study-blind/packet.json")
    cards = packet["cards"]
    a = load(runtime / "study-audit-a/votes.json")
    b = load(runtime / "study-audit-b/votes.json")
    disputed = load(runtime / "study-arbitration/brief.json")["cases"]
    rulings = load(runtime / "study-arbitration/rulings.json")
    fidelity = load(runtime / "study-fidelity/votes.json")
    if set(a) != set(cards) or set(b) != set(cards) or set(disputed) != set(rulings):
        raise ValueError("Incomplete independent audit")
    decisions = {k: rulings.get(k, dict(status="resolved", **a[k])) for k in cards}
    save(private / "consensus.json", decisions)
    silver = [k for k in cards if k.startswith("s-")]
    oracle = [k for k in cards if k not in silver]
    outcome = Counter(row["status"] for row in rulings.values())
    fidelity_counts, affected = Counter(), set()
    for domain in DOMAINS:
        rows = load(runtime / "study-writers" / domain / "paraphrases.json")
        for cid, texts in rows.items():
            if len(fidelity[cid]) != len(texts):
                raise ValueError("Unreviewed paraphrase")
            for text, vote in zip(texts, fidelity[cid]):
                state = vote["faithful"]
                fidelity_counts[{True: "faithful", False: "changed", None: "disputed"}[state]] += 1
                if state is not True:
                    affected.add((domain, text.strip()))
    flagged_cards = {cid for cid, row in cards.items()
                     if (row["family"].split("/")[0], row["text"]) in affected}
    link = load(private / "audit-source-index.json")
    flagged_requests = [rid for rid, ids in link.items() if flagged_cards.intersection(ids)]
    save(private / "flagged-request-ids.json", sorted(flagged_requests))
    result = dict(assessment="procedurally independent machine annotations; shared model family",
                  scope="audit unit is a distinct shopper clause within a visible family schema; repeated surface forms share one vote",
                  oracle_kind_agreement=agreement(a, b, oracle), silver_primary_kind_agreement=agreement(a, b, silver),
                  silver_requests=len(silver), silver_final_states=dict(Counter(decisions[k]["status"] for k in silver)),
                  disputes_reviewed=len(disputed), arbitration=dict(outcome), author_intents=len(fidelity),
                  paraphrase_fidelity=dict(fidelity_counts), affected_frozen_requests=len(flagged_requests),
                  treatment="The frozen primary analysis retains flagged cases; separate silver set is not included in the oracle leaderboard.")
    save(out, result)
    return result
