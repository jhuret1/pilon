"""Export an offline, French-language report from already scored experiment runs.

Each measured run supplies variant, domain, split, regime, cache_mode, case_ids,
metrics (scoring.score output), billing, usage and stats. Use phase="pilot" for
a pilot on the dev split; different phases and replicates stay separate. Runs
without metrics document unavailable arms. Rows with measurement="projection"
are displayed separately, with their optional projected_usd and assumptions.
"""

import csv
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from decimal import Decimal
from html import escape
from itertools import combinations
from pathlib import Path
from statistics import mean

from .scoring import ACTIONABLE, DOMAINS, RATES, UNATTRIBUTED, _metrics, _percentile


LABEL = {"opportunities": "Opportunités de schéma", "criteria": "Critères",
         "assignments": "Affectations SKU"}
CONTEXT = ("split", "phase", "regime", "cache_mode", "replicate")
PHASE = {"pilot": "Pilote", "dev": "Développement", "test": "Test réservé",
         "held-out": "Test réservé", "holdout": "Test réservé"}
CAUTIONS = [
    "Le score exact repose sur les identités canoniques et un appariement un à un. "
    "Les équivalences sémantiques attendent une adjudication indépendante à l’aveugle.",
    "Le micro regroupe les vrais positifs, les prédictions et les faits attendus. "
    "Le macro donne le même poids à chaque domaine du périmètre, y compris les domaines "
    "sans fait de la classe. Le scoreur attribue zéro aux ratios de dénominateur nul.",
    "Les scores portent sur des cas synthétiques. Un petit nombre de familles ou "
    "d’opportunités limite la précision. La validité textuelle d’une citation "
    "ne suffit pas à valider son interprétation.",
    "Les fronts de Pareto comparent le F1 micro des opportunités et le coût total "
    "facturé en USD sur les mêmes cas. Le rang 1 est le premier front. Les ex æquo "
    "restent au même rang. Les coûts inconnus excluent une variante du classement.",
    "Le protocole réserve la sélection au développement sur cas complets avec "
    "100 % de citations acceptées valides. Les cibles par classe d’écart sont "
    "80 % de précision et 70 % de rappel. Un rang descriptif ne constitue pas "
    "une recommandation de déploiement.",
]


def _known_cost(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def _micro(rows):
    return _metrics(*(sum(row[k] for row in rows) for k in ("tp", "predicted", "support")))


def _aggregate(rows):
    return {"micro": _micro(rows), "macro": {k: mean(r[k] for r in rows) for k in RATES},
            "domain_count": len(rows),
            "active_domain_count": sum(bool(r["support"] or r["predicted"]) for r in rows)}


def _group_key(run):
    return tuple(run[k] for k in CONTEXT)


def _overall(metrics, unit):
    return metrics[unit] if unit == "assignments" else metrics[unit]["overall"]


def _summarize(runs):
    groups = sorted(runs, key=lambda r: r["domain"])
    cases = {r["domain"]: r["case_ids"] for r in groups}
    encoded = json.dumps(cases, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    metrics = [r["metrics"] for r in groups]
    costs = [r["billing"].get("billed_usd") for r in groups]
    unknown = sum(not _known_cost(c) for c in costs)
    cost = None if unknown else float(sum(Decimal(str(c)) for c in costs))
    count = sum(len(ids) for ids in cases.values())
    classes = {}
    for unit in ("opportunities", "criteria"):
        kinds = sorted({kind for m in metrics for kind in m[unit]["per_kind"]})
        classes[unit] = {
            kind: _aggregate([m[unit]["per_kind"].get(kind, _metrics(0, 0, 0)) for m in metrics])
            for kind in kinds
        }
    return {
        **{k: groups[0][k] for k in CONTEXT}, "variant": groups[0]["variant"],
        "domains": list(cases), "case_count": count,
        "case_set_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        "scores": {u: _aggregate([_overall(m, u) for m in metrics]) for u in DOMAINS},
        "per_class": classes, "billed_usd": cost, "unknown_cost_runs": unknown,
        "usd_per_1000_requests": 1000 * cost / count if cost is not None and count else None,
        "complete_case_ids": all(
            r["case_ids"] and len(r["case_ids"]) == r["metrics"]["coverage"]["requests"]
            for r in groups
        ),
    }


def _fronts(groups):
    """Successive nondominated fronts, maximizing F1 and minimizing actual cost."""
    points = {g["variant"]: (g["scores"]["opportunities"]["micro"]["f1"], g["billed_usd"])
              for g in groups}
    ranks = {}
    level = 1
    while points:
        front = []
        for variant, (quality, cost) in points.items():
            if not any(q >= quality and c <= cost and (q > quality or c < cost)
                       for q, c in points.values()):
                front.append(variant)
        for variant in sorted(front):
            ranks[variant] = level
            del points[variant]
        level += 1
    return ranks


def _family_intervals(left, right, samples=1000, seed=1729):
    """Paired micro-rate differences, sampling families within each domain."""
    strata = []
    for l_run, r_run in zip(left, right, strict=True):
        l_groups = l_run["metrics"].get("by_family")
        r_groups = r_run["metrics"].get("by_family")
        if not isinstance(l_groups, dict) or not isinstance(r_groups, dict):
            return {"status": "missing_family_counts"}
        names = sorted(set(l_groups) - {UNATTRIBUTED})
        if not names or set(names) != set(r_groups) - {UNATTRIBUTED}:
            return {"status": "unpaired_families"}
        for unit in DOMAINS:
            if any(l_groups[f][unit]["support"] != r_groups[f][unit]["support"] for f in names):
                return {"status": "different_family_support"}
            for run, groups in ((l_run, l_groups), (r_run, r_groups)):
                totals = _micro([values[unit] for values in groups.values()])
                if totals != _overall(run["metrics"], unit):
                    return {"status": "inconsistent_family_counts"}
        strata.append((names, l_groups, r_groups))
    rng = random.Random(seed)
    draws = {u: {k: [] for k in RATES} for u in DOMAINS}
    for _ in range(samples):
        totals = [{u: [0, 0, 0] for u in DOMAINS} for _ in range(2)]
        for names, l_groups, r_groups in strata:
            weights = Counter(rng.choices(names, k=len(names)))
            weights[UNATTRIBUTED] = 1
            for family, weight in weights.items():
                for counts, groups in zip(totals, (l_groups, r_groups)):
                    if family not in groups:
                        continue
                    for unit, vals in groups[family].items():
                        for i, key in enumerate(("tp", "predicted", "support")):
                            counts[unit][i] += vals[key] * weight
        for unit in DOMAINS:
            l_rates, r_rates = (_metrics(*v[unit]) for v in totals)
            for key in RATES:
                draws[unit][key].append(r_rates[key] - l_rates[key])
    intervals = {}
    for unit, rates in draws.items():
        intervals[unit] = {}
        for key, values in rates.items():
            values.sort()
            intervals[unit][key] = [_percentile(values, q) for q in (0.025, 0.975)]
    return {"status": "computed", "samples": samples, "seed": seed,
            "families_by_domain": {r["domain"]: len(s[0]) for r, s in zip(left, strata)},
            "intervals": intervals}


def _compare(entries):
    candidates = defaultdict(list)
    for summary, inputs in entries:
        if summary["billed_usd"] is not None and summary["complete_case_ids"]:
            key = (_group_key(summary), summary["case_set_sha256"])
            candidates[key].append((summary, inputs))
    comparisons = []
    for group in candidates.values():
        counts = Counter(s["variant"] for s, _ in group)
        group = sorted((entry for entry in group if counts[entry[0]["variant"]] == 1),
                       key=lambda entry: entry[0]["variant"])
        if len(group) < 2:
            continue
        # Matching case IDs with different oracle counts cannot support a comparison.
        signatures = {tuple(_overall(r["metrics"], u)["support"] for r in runs for u in DOMAINS)
                      for _, runs in group}
        if len(signatures) != 1:
            continue
        first = group[0][0]
        ranks = _fronts([s for s, _ in group])
        pairs = []
        for (l_sum, left), (r_sum, right) in combinations(group, 2):
            pairs.append({"baseline": l_sum["variant"], "candidate": r_sum["variant"],
                          "delta": {u: {k: r_sum["scores"][u]["micro"][k] -
                                           l_sum["scores"][u]["micro"][k] for k in RATES}
                                    for u in DOMAINS},
                          "family_bootstrap_95": _family_intervals(left, right)})
        comparisons.append({**{k: first[k] for k in CONTEXT}, "domains": first["domains"],
                            "case_set_sha256": first["case_set_sha256"],
                            "case_count": first["case_count"], "pareto_ranks": ranks,
                            "pairs": pairs})
    return comparisons


def _build(runs):
    measured, unavailable, projections = [], [], []
    for source in runs:
        run = dict(source)
        run.setdefault("phase", run["split"])
        run.setdefault("replicate", "")
        if run.get("measurement") == "projection":
            projections.append(run)
            continue
        if not run.get("metrics") or run.get("status") in {"unavailable", "skipped", "not_run"}:
            unavailable.append(run)
            continue
        ids = run.get("case_ids", [])
        if not isinstance(ids, (list, tuple)) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError("case_ids must contain nonempty string identifiers")
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate case_ids in a run")
        run["case_ids"] = sorted(ids)
        run["billing"] = run.get("billing") or {}
        measured.append(run)
    by_variant = defaultdict(list)
    entries = []
    for run in measured:
        entries.append((_summarize([run]), [run]))
        by_variant[_group_key(run), run["variant"]].append(run)
    notes = []
    for (_, variant), group in by_variant.items():
        domains = [r["domain"] for r in group]
        if len(group) > 1 and len(domains) == len(set(domains)):
            ordered = sorted(group, key=lambda r: r["domain"])
            entries.append((_summarize(ordered), ordered))
        elif len(domains) != len(set(domains)):
            notes.append(f"{variant} présente plusieurs mesures du même domaine dans ce "
                         "contexte. L’agrégation interdomaines attend un identifiant de répétition.")
    return {"schema_version": 1, "matching": {"canonical": "exact", "semantic": "pending_blind_adjudication"},
            "measured_runs": measured, "summaries": [summary for summary, _ in entries],
            "comparisons": _compare(entries), "unavailable": unavailable,
            "projections": projections, "caveats": CAUTIONS + notes}


def _csv_rows(summaries):
    for item in summaries:
        base = {k: item[k] for k in (*CONTEXT, "variant", "case_count", "case_set_sha256",
                                      "billed_usd", "unknown_cost_runs", "usd_per_1000_requests")}
        base["domains"] = ",".join(item["domains"])
        for unit in DOMAINS:
            scores = {"": item["scores"][unit], **item["per_class"].get(unit, {})}
            for kind, values in scores.items():
                for method in ("micro", "macro"):
                    yield {**base, "unit": unit, "kind": kind, "aggregation": method,
                           "domain_count": values["domain_count"],
                           "active_domain_count": values["active_domain_count"], **values[method]}


def _fmt(value, digits=3):
    if value is None:
        return "n.d."
    if isinstance(value, float):
        return f"{value:.{digits}f}".replace(".", ",")
    return str(value)


def _detail(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if value else "—"


def _scope(item):
    domains = ", ".join(item["domains"])
    return f"{domains} · {item['case_count']} cas · {item['case_set_sha256'][:8]}"


def _context_title(item):
    fields = [PHASE.get(item["phase"], item["phase"]), item["split"], item["regime"],
              item["cache_mode"]]
    if item["replicate"] != "":
        fields.append(f"répétition {item['replicate']}")
    return " · ".join(map(str, fields))


class _Document:
    """Render the same data and headings into the two human-readable formats."""

    def __init__(self):
        self.html = []
        self.md = []

    def heading(self, level, title):
        self.html.append(f"<h{level}>{escape(title)}</h{level}>")
        self.md.append("#" * level + " " + self._md_cell(title))

    def paragraph(self, text):
        self.html.append(f"<p>{escape(text)}</p>")
        self.md.append(self._md_cell(text))

    @staticmethod
    def _md_cell(value):
        return escape(str(value), quote=False).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")

    def table(self, headers, rows):
        self.html.append('<div class="table-wrap"><table><thead><tr>' +
                         "".join(f'<th scope="col">{escape(h)}</th>' for h in headers) +
                         "</tr></thead><tbody>")
        md_rows = [headers, ["---"] * len(headers)]
        for row in rows:
            formatted = [_fmt(v) for v in row]
            md_rows.append(formatted)
            self.html.append("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in formatted) + "</tr>")
        self.html.append("</tbody></table></div>")
        self.md.append("\n".join("| " + " | ".join(map(self._md_cell, r)) + " |" for r in md_rows))


def _score_tables(doc, summaries):
    headers = ["Variante", "Périmètre", "Unité", "VP", "FP", "FN", "Prédits", "Attendus",
               "Précision", "Rappel", "F1"]
    doc.heading(3, "Scores micro")
    rows = []
    macro = []
    classes = []
    for item in summaries:
        prefix = [item["variant"], _scope(item)]
        for unit in ("opportunities", "criteria", "assignments"):
            group = item["scores"][unit]
            counts = group["micro"]
            rows.append([*prefix, LABEL[unit], *(counts[k] for k in
                        ("tp", "fp", "fn", "predicted", "support", *RATES))])
            if len(item["domains"]) > 1:
                macro.append([*prefix, LABEL[unit], group["active_domain_count"],
                              group["domain_count"], *(group["macro"][k] for k in RATES)])
            for kind, values in item["per_class"].get(unit, {}).items():
                m = values["micro"]
                target = "—"
                if unit == "opportunities" and kind in ACTIONABLE and m["support"]:
                    target = "Atteint" if m["precision"] >= .8 and m["recall"] >= .7 else "Sous le seuil"
                classes.append([*prefix, LABEL[unit], kind, m["tp"], m["predicted"], m["support"],
                                *(m[k] for k in RATES), target])
    doc.table(headers, rows)
    if macro:
        doc.heading(3, "Scores macro interdomaines")
        doc.table(["Variante", "Périmètre", "Unité", "Domaines actifs", "Domaines moyennés",
                   "Précision", "Rappel", "F1"], macro)
    doc.heading(3, "Résultats micro par classe")
    doc.table(["Variante", "Périmètre", "Unité", "Classe", "VP", "Prédits", "Attendus",
               "Précision", "Rappel", "F1", "Cible d’écart"], classes)


def _diagnostics(doc, runs):
    coverage, failures, evidence, resources = [], [], [], []
    for run in runs:
        prefix = [run["variant"], run["domain"]]
        m = run["metrics"]
        c, f = m["coverage"], m["failures"]
        coverage.append([*prefix, c["requests"], c["requests_with_rows"],
                         c["requests_with_concrete_rows"], c["requests_with_only_abstentions"],
                         c["concrete_matched"], c["concrete_gold"], c["abstention_rows"]])
        failures.append([*prefix, f["reported_errors"], len(f["requests_without_rows"]),
                         _detail(f["malformed_packets"]), sum(f["duplicates"].values()),
                         _detail({k: v for k, v in f["rejected"].items() if v})])
        for unit, vals in m["evidence"].items():
            exact = m["exact_evidence"][unit]
            evidence.append([*prefix, LABEL[unit], vals["before"]["valid"], vals["before"]["total"],
                             vals["after"]["valid"], vals["after"]["total"], vals["rejected"],
                             exact["tp"], exact["support"], exact["f1"]])
        stats = run.get("stats") or {}
        resources.append([*prefix, _fmt(stats.get("wall_seconds")), _fmt(stats.get("cpu_seconds")),
                          stats.get("memory_peak_bytes"), _detail(run.get("usage")),
                          _detail({k: v for k, v in stats.items() if k not in
                                   {"wall_seconds", "cpu_seconds", "memory_peak_bytes"}})])
    doc.heading(3, "Couverture et abstentions")
    doc.table(["Variante", "Domaine", "Demandes", "Avec sortie", "Avec critère concret",
               "Abstention seule", "Critères concrets trouvés", "Critères concrets attendus",
               "Lignes d’abstention"], coverage)
    doc.heading(3, "Échecs et rejets")
    doc.table(["Variante", "Domaine", "Erreurs déclarées", "Demandes sans sortie", "Paquets malformés",
               "Doublons", "Rejets par motif"], failures)
    doc.heading(3, "Preuves et citations")
    doc.table(["Variante", "Domaine", "Unité", "Valides avant", "Total avant", "Valides après",
               "Total après", "Bloquées", "Bornes exactes VP", "Attendus", "F1 bornes exactes"], evidence)
    doc.heading(3, "Ressources mesurées")
    doc.table(["Variante", "Domaine", "Durée (s)", "CPU (s)", "Mémoire de pointe (octets)",
               "Utilisation déclarée", "Autres mesures"], resources)


def _rankings(doc, comparisons):
    doc.heading(3, "Comparaisons à cas identiques")
    if not comparisons:
        doc.paragraph("Classement indisponible sur ce périmètre. Il faut deux variantes "
                      "distinctes mesurées sur les mêmes cas avec un coût facturé connu.")
        return
    rows = []
    intervals = []
    reasons = {"missing_family_counts": "Comptes par famille indisponibles.",
               "unpaired_families": "Familles non appariables.",
               "different_family_support": "Supports différents dans les familles.",
               "inconsistent_family_counts": "Comptes par famille incohérents."}
    for item in comparisons:
        for variant, rank in item["pareto_ranks"].items():
            rows.append([_scope(item), variant, rank])
        for pair in item["pairs"]:
            boot = pair["family_bootstrap_95"]
            for unit in ("opportunities", "criteria", "assignments"):
                if boot["status"] == "computed":
                    lo, hi = boot["intervals"][unit]["f1"]
                    note = f"[{_fmt(lo)} ; {_fmt(hi)}]"
                    n = sum(boot["families_by_domain"].values())
                else:
                    note, n = reasons[boot["status"]], None
                intervals.append([_scope(item), pair["candidate"], pair["baseline"], LABEL[unit],
                                  pair["delta"][unit]["f1"], n, note])
    doc.table(["Périmètre", "Variante", "Rang de Pareto"], rows)
    doc.paragraph("Les écarts sont calculés dans le sens candidate moins référence. "
                  "L’intervalle à 95 % rééchantillonne les mêmes familles pour les deux "
                  "variantes dans chaque domaine, sur 1 000 tirages. Les faux positifs "
                  "sans famille restent fixes.")
    doc.table(["Périmètre", "Candidate", "Référence", "Unité", "Écart F1", "Familles",
               "IC apparié à 95 %"], intervals)


def _render(report):
    doc = _Document()
    doc.heading(1, "Évaluation expérimentale de PILON")
    measured = report["measured_runs"]
    doc.paragraph(f"{len(measured)} exécution(s) évaluée(s) sur "
                  f"{len({r['domain'] for r in measured})} domaine(s). "
                  "Les coûts correspondent à la facturation d’inférence déclarée en USD.")
    doc.heading(2, "Lecture des résultats")
    for line in report["caveats"]:
        doc.paragraph(line)
    groups = defaultdict(list)
    for item in report["summaries"]:
        groups[_group_key(item)].append(item)
    for key, items in groups.items():
        doc.heading(2, _context_title(items[0]))
        doc.heading(3, "Opportunités et coût facturé")
        doc.table(["Variante", "Périmètre", "F1 opportunités", "F1 affectations",
                   "USD facturés", "USD pour 1 000 demandes¹", "Coûts inconnus"],
                  [[s["variant"], _scope(s), s["scores"]["opportunities"]["micro"]["f1"],
                    s["scores"]["assignments"]["micro"]["f1"], _fmt(s["billed_usd"], 6),
                    _fmt(s["usd_per_1000_requests"], 6), s["unknown_cost_runs"]] for s in items])
        doc.paragraph("¹ Coût observé divisé par le nombre de demandes puis multiplié par "
                      "1 000. « n.d. » indique une valeur indisponible.")
        _rankings(doc, [c for c in report["comparisons"] if _group_key(c) == key])
        _score_tables(doc, items)
        _diagnostics(doc, [r for r in measured if _group_key(r) == key])
    doc.heading(2, "Variantes sans mesure")
    if report["unavailable"]:
        doc.table(["Variante", "Domaine", "Contexte", "État", "Motif"],
                  [[r["variant"], r["domain"], _context_title(r), r.get("status", "Indisponible"),
                    r.get("reason", "Mesure indisponible")] for r in report["unavailable"]])
    else:
        doc.paragraph("Aucune variante sans mesure signalée dans les entrées.")
    doc.heading(2, "Projections")
    if report["projections"]:
        doc.table(["Variante", "Domaine", "Contexte", "USD projetés", "Hypothèses"],
                  [[r["variant"], r["domain"], _context_title(r), r.get("projected_usd"),
                    r.get("assumptions", "Non précisées")] for r in report["projections"]])
    else:
        doc.paragraph("Aucune projection fournie.")
    return doc


STYLE = """
html{font:16px/1.5 system-ui,sans-serif;color:#142d37;background:#f4f6f5}
body{margin:0}main{max-width:92rem;margin:auto;padding:2rem clamp(1rem,4vw,4.5rem) 4rem}
h1,h2,h3{line-height:1.22;color:#123e43}h1{font-size:clamp(2rem,4vw,3.8rem);margin:.35em 0}
h2{margin:2rem 0 1rem;border-top:3px solid #236663;padding-top:1rem}
h3{margin:1.5rem 0 .65rem}p{max-width:83ch}.table-wrap{overflow-x:auto;border:1px solid #aebfb9}
table{width:100%;border-collapse:collapse;font-size:.88rem;background:white}
th,td{text-align:left;padding:.48rem .6rem;border-bottom:1px solid #d5dfdb;vertical-align:top}
td{font-variant-numeric:tabular-nums;overflow-wrap:anywhere}th{background:#164a4b;color:white}
tbody tr:nth-child(even){background:#eff4f1}@media print{main{padding:0}.table-wrap{overflow:visible}
table{font-size:8pt}h2,h3{break-after:avoid}tr{break-inside:avoid}}
"""


def export_report(runs, outdir):
    """Write report.{json,csv,md,html} and return their paths keyed by format."""
    report = _build(runs)
    document = _render(report)
    out = Path(outdir)
    paths = {k: out / name for k, name in (("json", "report.json"), ("csv", "report.csv"),
                                           ("markdown", "report.md"), ("html", "report.html"))}
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    out.mkdir(parents=True, exist_ok=True)
    paths["json"].write_text(payload + "\n", encoding="utf-8")
    fields = [*CONTEXT, "variant", "domains", "case_count", "case_set_sha256", "unit", "kind",
              "aggregation", "domain_count", "active_domain_count", "tp", "fp", "fn", "predicted",
              "support", *RATES, "billed_usd", "unknown_cost_runs", "usd_per_1000_requests"]
    with paths["csv"].open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(_csv_rows(report["summaries"]))
    paths["markdown"].write_text("\n\n".join(document.md) + "\n", encoding="utf-8")
    paths["html"].write_text('<!doctype html>\n<html lang="fr"><head><meta charset="utf-8">'
                             '<meta name="viewport" content="width=device-width, initial-scale=1">'
                             '<title>Évaluation expérimentale de PILON</title><style>' + STYLE +
                             '</style></head><body><main>\n' + "\n".join(document.html) +
                             '\n</main></body></html>\n', encoding="utf-8")
    return paths
