import json
import unittest

from experiments.scoring import compare_paired, retrieval_metrics, score


REQUESTS = [
    {"id": "q1", "family": "mugs", "text": "☕💙 émaillé, bleu"},
    {"id": "q2", "family": "towels", "text": "Je veux du coton"},
    {"id": "q3", "family": "mugs", "text": "Peut-être ?"},
]
PRODUCTS = [
    {"id": "r1", "product_id": "p1", "family": "mugs", "text": "Couleur bleu et poignée"},
    {"id": "r2", "product_id": "p1", "family": "mugs", "text": "Modèle azur"},
    {"id": "r3", "product_id": "p2", "family": "mugs", "text": "Couleur bleu et poignée"},
    {"id": "r4", "product_id": "p1", "family": "mugs", "text": "Anse bleue"},
]


def span(text, quote):
    start = text.index(quote)
    return {"quote": quote, "start": start, "end": start + len(quote)}


def criterion(query=0, quote="bleu", key="color", value="blue", kind="covered"):
    source = REQUESTS[query]
    return {
        "request_id": source["id"], "family": source["family"],
        "kind": kind, "key": key, "value": value,
        **span(source["text"], quote),
    }


def fact(record=0, quote="bleu"):
    source = PRODUCTS[record]
    return {
        "record_id": source["id"], "product_id": source["product_id"], "family": source["family"],
        "key": "color", "value": "blue", **span(source["text"], quote),
    }


def opp(kind, value):
    return {"family": "mugs", "key": "color", "kind": kind, "value": value}


def evaluate(gold, pred, **kwargs):
    return score(gold, pred, REQUESTS, PRODUCTS, **{"bootstrap_samples": 0, **kwargs})


class CriterionTests(unittest.TestCase):
    def test_exact_unicode_source_and_duplicates(self):
        row = criterion()
        gold = {"criteria": [row, row.copy()]}
        shifted = dict(row, start=row["start"] + 1, end=row["end"] + 1)
        prediction = {"criteria": [shifted, row, row, dict(row, key="Color")]}
        report = evaluate(gold, prediction)
        counts = report["criteria"]["per_kind"]["covered"]
        self.assertEqual((counts["tp"], counts["fp"], counts["fn"]), (1, 3, 0))
        self.assertEqual(counts["precision"], 0.25)
        self.assertEqual(report["evidence"]["criteria"]["before"],
                         {"valid": 3, "total": 4, "rate": 0.75})
        self.assertEqual(report["failures"]["duplicates"]["criteria"], 1)
        self.assertEqual(report["failures"]["rejected"]["criteria"]["invalid_quote"], 1)
        self.assertEqual(report["evidence"]["criteria"]["after"]["total"], 3)

    def test_unrelated_valid_span_distinguishable_from_exact_proof(self):
        row = criterion()
        wrong_quote = {**row, **span(REQUESTS[0]["text"], "émaillé")}
        report = evaluate({"criteria": [row]}, {"criteria": [wrong_quote]})
        self.assertEqual(report["criteria"]["overall"]["tp"], 1)
        self.assertEqual(report["exact_evidence"]["criteria"]["tp"], 0)

    def test_numeric_bool_offsets_nonfinite_values_and_empty_evidence(self):
        row = criterion()
        bad = [dict(row, **change) for change in (
            {"start": False}, {"end": 99}, {"quote": "", "start": 2, "end": 2},
            {"quote": " " , "start": 2, "end": 3}, {"value": float("nan")},
            {"request_id": []}, {"kind": {}}, {"key": []},
        )]
        report = evaluate({"criteria": [row]}, {"criteria": bad})
        counts = report["criteria"]["overall"]
        self.assertEqual((counts["tp"], counts["fp"], counts["fn"]), (0, 8, 1))
        json.dumps(report, allow_nan=False)

    def test_explicit_abstention_can_be_correct_or_wrong_and_errors_stay_counted(self):
        ambiguous = criterion(2, "Peut-être", "", "", "unresolved")
        cotton = criterion(1, "coton", "material", "cotton")
        first = {"request_id": "q3", "family": "mugs", "kind": "unresolved"}
        wrong = dict(first, request_id="q1", key=None, value=None)
        report = evaluate({"criteria": [ambiguous, cotton, criterion()]},
                          {"criteria": [first, wrong], "errors": [{"request_id": "q2"}]})
        self.assertEqual(report["criteria"]["per_kind"]["unresolved"]["tp"], 1)
        self.assertEqual(report["criteria"]["per_kind"]["unresolved"]["fp"], 1)
        self.assertEqual(report["criteria"]["per_kind"]["covered"]["fn"], 2)
        self.assertEqual(report["exact_evidence"]["criteria"]["tp"], 0)
        self.assertEqual(report["coverage"]["abstention_rows"], 2)
        self.assertEqual(report["coverage"]["requests_with_only_abstentions"], 2)
        self.assertEqual(report["coverage"]["requests"], 3)
        self.assertEqual(report["failures"]["reported_errors"], 1)
        self.assertEqual(report["failures"]["requests_without_rows"], ["q2"])
        self.assertEqual(report["failures"]["error_requests"], ["q2"])

    def test_no_aliases_or_type_coercion(self):
        row = criterion(value=0)
        report = evaluate({"criteria": [row]},
                          {"criteria": [dict(row, value=v) for v in (False, "0", "zero")]})
        self.assertEqual(report["criteria"]["overall"]["tp"], 0)
        self.assertEqual(report["criteria"]["overall"]["fp"], 3)

    def test_wrong_family_and_unknown_requests_cannot_improve_score(self):
        row = criterion()
        report = evaluate({"criteria": [row]}, {"criteria": [
            dict(row, family="towels"), dict(row, request_id="ghost", family="injected")]})
        self.assertEqual(report["criteria"]["overall"]["fp"], 2)
        self.assertEqual(report["by_family"]["mugs"]["criteria"]["fp"], 1)
        self.assertEqual(report["by_family"]["__unattributed__"]["criteria"]["fp"], 1)


class OpportunityAndAssignmentTests(unittest.TestCase):
    def test_opportunity_comparison_scopes_values_only_to_missing_values(self):
        expected = [opp("missing_value", "blue"), opp("derivable", None),
                    opp("missing_attribute", "observed example")]
        predicted = [opp("missing_value", "green"), opp("derivable", "irrelevant"),
                     opp("missing_attribute", None), opp("covered", None),
                     opp("missing_attribute", "two")]
        report = evaluate({"opportunities": expected}, {"opportunities": predicted})
        counts = report["opportunities"]["overall"]
        self.assertEqual((counts["tp"], counts["fp"], counts["fn"]), (2, 3, 1))
        self.assertEqual(report["failures"]["duplicates"]["opportunities"], 1)

    def test_annotated_alternatives_are_one_fact_and_compete_for_one_tp(self):
        gold = [fact(), fact(1, "azur")]
        exact = fact(1, "azur")
        broad = {**fact(), **span(PRODUCTS[0]["text"], "Couleur bleu")}
        for rows in ([broad, exact], [exact, broad]):
            report = evaluate({"assignments": gold}, {"assignments": rows})
            self.assertEqual(report["assignments"]["tp"], 1)
            self.assertEqual(report["assignments"]["support"], 1)
            self.assertEqual(report["assignments"]["fp"], 1)
            self.assertEqual(report["exact_evidence"]["assignments"]["tp"], 1)
        report = evaluate({"assignments": gold}, {"assignments": [broad]})
        self.assertEqual(report["assignments"]["tp"], 1)
        self.assertEqual(report["exact_evidence"]["assignments"]["tp"], 0)

    def test_wrong_record_wrong_sku_and_valid_but_unsupported_quote(self):
        gold = [fact()]
        pred = [{**fact(2), "product_id": "p1"}, fact(2), fact(3, "Anse"),
                fact(0, "poignée"), dict(fact(), record_id="n/a")]
        report = evaluate({"assignments": gold}, {"assignments": pred})
        counts = report["assignments"]
        self.assertEqual((counts["tp"], counts["fp"], counts["fn"]), (0, 5, 1))
        self.assertEqual(report["evidence"]["assignments"]["before"]["valid"], 4)
        self.assertEqual(report["evidence"]["assignments"]["after"]["total"], 3)
        self.assertEqual(report["failures"]["rejected"]["assignments"]["unsupported_fact"], 2)


class AggregateTests(unittest.TestCase):
    def test_empty_and_malformed_outputs(self):
        report = evaluate({"criteria": [criterion()]}, {"criteria": {}, "assignments": [None]})
        self.assertEqual(report["criteria"]["overall"]["fp"], 1)
        self.assertEqual(report["criteria"]["overall"]["fn"], 1)
        self.assertEqual(report["assignments"]["fp"], 1)
        self.assertEqual(report["failures"]["malformed_packets"], {"criteria": 1})
        self.assertEqual(evaluate({"criteria": [criterion()]}, None)["criteria"]["overall"]["fn"], 1)
        result = score({}, {}, [], [], bootstrap_samples=5)
        self.assertEqual(result["coverage"]["requests"], 0)
        self.assertEqual(result["assignments"]["f1"], 0.0)
        self.assertEqual(result["family_bootstrap_95"]["intervals"], {})

    def test_invalid_gold_and_ambiguous_source_ids_fail_clearly(self):
        with self.assertRaisesRegex(ValueError, "Invalid gold"):
            evaluate({"criteria": [dict(criterion(), end=100)]}, {})
        with self.assertRaisesRegex(ValueError, "duplicate source ID"):
            score({}, {}, REQUESTS + REQUESTS, [])

    def test_cluster_bootstrap_and_macro_differ_from_pooled_score(self):
        gold = {"criteria": [criterion(), criterion(0, "émaillé", "finish", "glazed"),
                             criterion(1, "coton", "material", "cotton")]}
        pred = {"criteria": gold["criteria"][:2]}
        report = evaluate(gold, pred, bootstrap_samples=150, seed=95)
        self.assertEqual(report["macro_family"]["criteria"]["f1"], 0.5)
        self.assertEqual(report["criteria"]["overall"]["f1"], 0.8)
        intervals = report["family_bootstrap_95"]
        self.assertEqual(intervals["intervals"]["criteria"]["f1"], [0.0, 1.0])
        self.assertEqual(intervals, evaluate(gold, pred, bootstrap_samples=150, seed=95)
                         ["family_bootstrap_95"])

    def test_paired_equal_predictions_and_change_direction(self):
        gold = {"criteria": [criterion()]}
        equal = compare_paired(gold, gold, gold, REQUESTS, PRODUCTS, bootstrap_samples=60)
        self.assertEqual(equal["delta"]["criteria"]["f1"], 0)
        self.assertEqual(equal["family_bootstrap_95"]["intervals"]["criteria"]["f1"], [0, 0])
        improved = compare_paired(gold, {}, gold, REQUESTS, PRODUCTS, bootstrap_samples=30)
        self.assertEqual(improved["delta"]["criteria"]["f1"], 1.0)

    def test_retrieval_empty_gold_missing_rankings_and_duplicate_ranks(self):
        oracle = {"q1": ["a", "b"], "q2": ["c"], "q3": []}
        run = {"q1": ["x", "a", "a", "b"], "extra": ["bad"]}
        report = retrieval_metrics(oracle, run, k=3)
        self.assertEqual(report["queries"], 4)
        self.assertEqual(report["hits"], 1)
        self.assertEqual(report["micro_recall_at_k"], 1 / 3)
        self.assertEqual(report["recall_at_k"], 0.25)
        self.assertEqual(report["mrr_at_k"], 0.25)
        self.assertEqual(report["precision_at_k"], 1 / 12)
        self.assertEqual(report["missing_rankings"], 2)
        self.assertEqual(report["extra_queries"], 1)
        with self.assertRaises(ValueError):
            retrieval_metrics({"q": ["a"]}, {"q": "a"})


if __name__ == "__main__":
    unittest.main()
