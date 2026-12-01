# Évaluation expérimentale de PILON

3 exécution(s) évaluée(s) sur 3 domaine(s). Les coûts correspondent à la facturation d’inférence déclarée en USD.

## Lecture des résultats

Le score exact repose sur les identités canoniques et un appariement un à un. Les équivalences sémantiques attendent une adjudication indépendante à l’aveugle.

Le micro regroupe les vrais positifs, les prédictions et les faits attendus. Le macro donne le même poids à chaque domaine du périmètre, y compris les domaines sans fait de la classe. Le scoreur attribue zéro aux ratios de dénominateur nul.

Les scores portent sur des cas synthétiques. Un petit nombre de familles ou d’opportunités limite la précision. La validité textuelle d’une citation ne suffit pas à valider son interprétation.

Les fronts de Pareto comparent le F1 micro des opportunités et le coût total facturé en USD sur les mêmes cas. Le rang 1 est le premier front. Les ex æquo restent au même rang. Les coûts inconnus excluent une variante du classement.

Le protocole réserve la sélection au développement sur cas complets avec 100 % de citations acceptées valides. Les cibles par classe d’écart sont 80 % de précision et 70 % de rappel. Un rang descriptif ne constitue pas une recommandation de déploiement.

## Développement · dev · common · cold

### Opportunités et coût facturé

| Variante | Périmètre | F1 opportunités | F1 affectations | USD facturés | USD pour 1 000 demandes¹ | Coûts inconnus |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy · 100 cas · 34b1e244 | 0,250 | 0,065 | 0,000000 | 0,000000 | 0 |
| B0 | fashion · 100 cas · d2a74cf3 | 0,545 | 0,330 | 0,000000 | 0,000000 | 0 |
| B0 | maison · 100 cas · 2cb82dc5 | 0,364 | 0,105 | 0,000000 | 0,000000 | 0 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | 0,400 | 0,174 | 0,000000 | 0,000000 | 0 |

¹ Coût observé divisé par le nombre de demandes puis multiplié par 1 000. « n.d. » indique une valeur indisponible.

### Comparaisons à cas identiques

Classement indisponible sur ce périmètre. Il faut deux variantes distinctes mesurées sur les mêmes cas avec un coût facturé connu.

### Scores micro

| Variante | Périmètre | Unité | VP | FP | FN | Prédits | Attendus | Précision | Rappel | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | 1 | 1 | 5 | 2 | 6 | 0,500 | 0,167 | 0,250 |
| B0 | diy · 100 cas · 34b1e244 | Critères | 29 | 76 | 133 | 105 | 162 | 0,276 | 0,179 | 0,217 |
| B0 | diy · 100 cas · 34b1e244 | Affectations SKU | 3 | 9 | 77 | 12 | 80 | 0,250 | 0,037 | 0,065 |
| B0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | 3 | 0 | 5 | 3 | 8 | 1,000 | 0,375 | 0,545 |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | 37 | 66 | 125 | 103 | 162 | 0,359 | 0,228 | 0,279 |
| B0 | fashion · 100 cas · d2a74cf3 | Affectations SKU | 19 | 2 | 75 | 21 | 94 | 0,905 | 0,202 | 0,330 |
| B0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | 2 | 2 | 5 | 4 | 7 | 0,500 | 0,286 | 0,364 |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | 32 | 75 | 130 | 107 | 162 | 0,299 | 0,198 | 0,238 |
| B0 | maison · 100 cas · 2cb82dc5 | Affectations SKU | 6 | 18 | 84 | 24 | 90 | 0,250 | 0,067 | 0,105 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 6 | 3 | 15 | 9 | 21 | 0,667 | 0,286 | 0,400 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 98 | 217 | 388 | 315 | 486 | 0,311 | 0,202 | 0,245 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 28 | 29 | 236 | 57 | 264 | 0,491 | 0,106 | 0,174 |

### Scores macro interdomaines

| Variante | Périmètre | Unité | Domaines actifs | Domaines moyennés | Précision | Rappel | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 3 | 3 | 0,667 | 0,276 | 0,386 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 3 | 3 | 0,311 | 0,202 | 0,245 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 3 | 3 | 0,468 | 0,102 | 0,167 |

### Résultats micro par classe

| Variante | Périmètre | Unité | Classe | VP | Prédits | Attendus | Précision | Rappel | F1 | Cible d’écart |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_attribute | 0 | 1 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_value | 1 | 1 | 2 | 1,000 | 0,500 | 0,667 | Sous le seuil |
| B0 | diy · 100 cas · 34b1e244 | Critères | covered | 21 | 22 | 89 | 0,955 | 0,236 | 0,378 | — |
| B0 | diy · 100 cas · 34b1e244 | Critères | derivable | 0 | 0 | 22 | 0,000 | 0,000 | 0,000 | — |
| B0 | diy · 100 cas · 34b1e244 | Critères | missing_attribute | 0 | 41 | 30 | 0,000 | 0,000 | 0,000 | — |
| B0 | diy · 100 cas · 34b1e244 | Critères | missing_value | 3 | 3 | 15 | 1,000 | 0,200 | 0,333 | — |
| B0 | diy · 100 cas · 34b1e244 | Critères | unresolved | 5 | 39 | 6 | 0,128 | 0,833 | 0,222 | — |
| B0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_attribute | 2 | 2 | 2 | 1,000 | 1,000 | 1,000 | Atteint |
| B0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_value | 1 | 1 | 4 | 1,000 | 0,250 | 0,400 | Sous le seuil |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | covered | 23 | 31 | 79 | 0,742 | 0,291 | 0,418 | — |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | derivable | 0 | 0 | 26 | 0,000 | 0,000 | 0,000 | — |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | missing_attribute | 6 | 30 | 25 | 0,200 | 0,240 | 0,218 | — |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | missing_value | 2 | 2 | 26 | 1,000 | 0,077 | 0,143 | — |
| B0 | fashion · 100 cas · d2a74cf3 | Critères | unresolved | 6 | 40 | 6 | 0,150 | 1,000 | 0,261 | — |
| B0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_attribute | 0 | 2 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_value | 2 | 2 | 3 | 1,000 | 0,667 | 0,800 | Sous le seuil |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | covered | 22 | 35 | 76 | 0,629 | 0,289 | 0,396 | — |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | derivable | 0 | 0 | 33 | 0,000 | 0,000 | 0,000 | — |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | missing_attribute | 0 | 36 | 28 | 0,000 | 0,000 | 0,000 | — |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | missing_value | 7 | 7 | 19 | 1,000 | 0,368 | 0,538 | — |
| B0 | maison · 100 cas · 2cb82dc5 | Critères | unresolved | 3 | 29 | 6 | 0,103 | 0,500 | 0,171 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | derivable | 0 | 0 | 6 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_attribute | 2 | 5 | 6 | 0,400 | 0,333 | 0,364 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_value | 4 | 4 | 9 | 1,000 | 0,444 | 0,615 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | covered | 66 | 88 | 244 | 0,750 | 0,270 | 0,398 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | derivable | 0 | 0 | 81 | 0,000 | 0,000 | 0,000 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_attribute | 6 | 107 | 83 | 0,056 | 0,072 | 0,063 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_value | 12 | 12 | 60 | 1,000 | 0,200 | 0,333 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | unresolved | 14 | 108 | 18 | 0,130 | 0,778 | 0,222 | — |

### Couverture et abstentions

| Variante | Domaine | Demandes | Avec sortie | Avec critère concret | Abstention seule | Critères concrets trouvés | Critères concrets attendus | Lignes d’abstention |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 100 | 100 | 61 | 39 | 24 | 156 | 39 |
| B0 | fashion | 100 | 100 | 60 | 40 | 31 | 156 | 40 |
| B0 | maison | 100 | 100 | 71 | 29 | 29 | 156 | 29 |

### Échecs et rejets

| Variante | Domaine | Erreurs déclarées | Demandes sans sortie | Paquets malformés | Doublons | Rejets par motif |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 9}, "criteria": {"unexpected_fact": 76}, "opportunities": {"unexpected_fact": 1}} |
| B0 | fashion | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 2}, "criteria": {"unexpected_fact": 66}} |
| B0 | maison | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 18}, "criteria": {"unexpected_fact": 75}, "opportunities": {"unexpected_fact": 2}} |

### Preuves et citations

| Variante | Domaine | Unité | Valides avant | Total avant | Valides après | Total après | Bloquées | Bornes exactes VP | Attendus | F1 bornes exactes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | Critères | 66 | 66 | 66 | 66 | 0 | 0 | 162 | 0,000 |
| B0 | diy | Affectations SKU | 12 | 12 | 12 | 12 | 0 | 3 | 80 | 0,065 |
| B0 | fashion | Critères | 63 | 63 | 63 | 63 | 0 | 0 | 162 | 0,000 |
| B0 | fashion | Affectations SKU | 21 | 21 | 21 | 21 | 0 | 19 | 94 | 0,330 |
| B0 | maison | Critères | 78 | 78 | 78 | 78 | 0 | 0 | 162 | 0,000 |
| B0 | maison | Affectations SKU | 24 | 24 | 24 | 24 | 0 | 6 | 90 | 0,105 |

### Ressources mesurées

| Variante | Domaine | Durée (s) | CPU (s) | Mémoire de pointe (octets) | Utilisation déclarée | Autres mesures |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 0,153 | 0,141 | 133532 | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| B0 | fashion | 0,112 | 0,109 | 112253 | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| B0 | maison | 0,123 | 0,125 | 146831 | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |

## Variantes sans mesure

Aucune variante sans mesure signalée dans les entrées.

## Projections

Aucune projection fournie.
