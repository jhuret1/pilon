import csv
import json
import unittest
from tempfile import TemporaryDirectory

from experiments.reporting import export_report
from experiments.scoring import score


def run(variant, domain="diy", ids=("q",), correct=True, cost=0, **extra):
    requests = [{"id": q, "family": q, "text": "rouge"} for q in ids]
    facts = [{"family": q, "kind": "missing_attribute", "key": "couleur"} for q in ids]
    metrics = score({"opportunities": facts}, {"opportunities": facts if correct else []},
                    requests, [], bootstrap_samples=0)
    return {"variant": variant, "domain": domain, "phase": "pilot", "split": "dev",
            "regime": "common", "cache_mode": "cold", "metrics": metrics,
            "case_ids": list(ids), "billing": {"billed_usd": cost}, "usage": {},
            "stats": {}, **extra}


class ReportTest(unittest.TestCase):
    def test_domain_aggregation_and_paired_fronts(self):
        runs = [run(v, d, ids, good, cost) for v in ("B0", "B1") for d, ids, good, cost in
                [("a", ("q",), True, .1), ("b", ("r", "s", "t"), False, .2)]]
        with TemporaryDirectory() as output:
            paths = export_report(runs, output)
            report = json.loads(paths["json"].read_text(encoding="utf-8"))
            all_domains = next(s for s in report["summaries"] if s["domains"] == ["a", "b"])
            opp = all_domains["scores"]["opportunities"]
            self.assertEqual((opp["micro"]["tp"], opp["micro"]["support"], opp["micro"]["f1"]),
                             (1, 4, .4))
            self.assertEqual(opp["macro"]["f1"], .5)
            self.assertEqual(opp["domain_count"], 2)
            self.assertEqual(all_domains["billed_usd"], .3)
            self.assertEqual(all_domains["per_class"]["opportunities"]["missing_attribute"], opp)
            comparison = next(c for c in report["comparisons"] if len(c["domains"]) == 2)
            self.assertEqual(comparison["pareto_ranks"], {"B0": 1, "B1": 1})
            boot = comparison["pairs"][0]["family_bootstrap_95"]
            self.assertEqual(boot["families_by_domain"], {"a": 1, "b": 3})
            self.assertEqual(boot["intervals"]["opportunities"]["f1"], [0, 0])
            with paths["csv"].open(encoding="utf-8", newline="") as stream:
                csv_rows = list(csv.DictReader(stream))
            self.assertTrue(any(r["domains"] == "a,b" and r["kind"] == "missing_attribute"
                                and r["aggregation"] == "macro" for r in csv_rows))
            self.assertIn("Scores macro interdomaines", paths["html"].read_text(encoding="utf-8"))
            self.assertIn("adjudication", paths["markdown"].read_text(encoding="utf-8"))

    def test_unknown_cost_or_unmatched_or_unavailable_cannot_rank(self):
        entries = [run("A"), run("B", cost=None), run("C", ids=("other",)),
                   run("D", cache_mode="warm"), run("E", split="test", phase="test"),
                   run("F", phase="dev"), run("G", regime="free"),
                   run("H", measurement="projection", projected_usd=1),
                   run("J", metrics=None, status="skipped", reason="<absent>")]
        with TemporaryDirectory() as output:
            paths = export_report(entries, output)
            report = json.loads(paths["json"].read_text(encoding="utf-8"))
            self.assertFalse(report["comparisons"])
            self.assertEqual(len(report["summaries"]), 7)
            unknown = next(s for s in report["summaries"] if s["variant"] == "B")
            self.assertIsNone(unknown["billed_usd"])
            self.assertEqual(len(report["projections"]), 1)
            self.assertEqual(len(report["unavailable"]), 1)
            html = paths["html"].read_text(encoding="utf-8")
            self.assertIn('lang="fr"', html)
            self.assertIn("&lt;absent&gt;", html)
            self.assertIn("Test réservé", html)

    def test_duplicate_replicates_and_missing_family_counts(self):
        runs = [run("A"), run("A"), run("B", cost=2, correct=False), run("C")]
        del runs[2]["metrics"]["by_family"]
        with TemporaryDirectory() as output:
            paths = export_report(runs, output)
            report = json.loads(paths["json"].read_text(encoding="utf-8"))
            comparison, = report["comparisons"]
            self.assertEqual(comparison["pareto_ranks"], {"B": 2, "C": 1})
            self.assertEqual(comparison["pairs"][0]["family_bootstrap_95"]["status"],
                             "missing_family_counts")
