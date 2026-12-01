# Évaluation expérimentale de PILON

6 exécution(s) évaluée(s) sur 3 domaine(s). Les coûts correspondent à la facturation d’inférence déclarée en USD.

## Lecture des résultats

Le score exact repose sur les identités canoniques et un appariement un à un. Les équivalences sémantiques attendent une adjudication indépendante à l’aveugle.

Le micro regroupe les vrais positifs, les prédictions et les faits attendus. Le macro donne le même poids à chaque domaine du périmètre, y compris les domaines sans fait de la classe. Le scoreur attribue zéro aux ratios de dénominateur nul.

Les scores portent sur des cas synthétiques. Un petit nombre de familles ou d’opportunités limite la précision. La validité textuelle d’une citation ne suffit pas à valider son interprétation.

Les fronts de Pareto comparent le F1 micro des opportunités et le coût total facturé en USD sur les mêmes cas. Le rang 1 est le premier front. Les ex æquo restent au même rang. Les coûts inconnus excluent une variante du classement.

Le protocole réserve la sélection au développement sur cas complets avec 100 % de citations acceptées valides. Les cibles par classe d’écart sont 80 % de précision et 70 % de rappel. Un rang descriptif ne constitue pas une recommandation de déploiement.

## Pilote · dev · common · warm

### Opportunités et coût facturé

| Variante | Périmètre | F1 opportunités | F1 affectations | USD facturés | USD pour 1 000 demandes¹ | Coûts inconnus |
| --- | --- | --- | --- | --- | --- | --- |
| B1 | diy · 10 cas · ed9844e6 | 0,095 | 0,000 | 0,001361 | 0,136125 | 0 |
| B1 | fashion · 10 cas · 771c89e5 | 0,190 | 0,000 | 0,004423 | 0,442260 | 0 |
| B1 | maison · 10 cas · 7320c39b | 0,095 | 0,000 | 0,005973 | 0,597270 | 0 |
| P0 | diy · 10 cas · ed9844e6 | 0,000 | 0,000 | 0,003488 | 0,348765 | 0 |
| P0 | fashion · 10 cas · 771c89e5 | 0,000 | 0,000 | 0,003350 | 0,334950 | 0 |
| P0 | maison · 10 cas · 7320c39b | 0,000 | 0,000 | 0,003724 | 0,372420 | 0 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | 0,119 | 0,000 | 0,011757 | 0,391885 | 0 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | 0,000 | 0,000 | 0,010561 | 0,352045 | 0 |

¹ Coût observé divisé par le nombre de demandes puis multiplié par 1 000. « n.d. » indique une valeur indisponible.

### Comparaisons à cas identiques

| Périmètre | Variante | Rang de Pareto |
| --- | --- | --- |
| diy · 10 cas · ed9844e6 | B1 | 1 |
| diy · 10 cas · ed9844e6 | P0 | 2 |
| fashion · 10 cas · 771c89e5 | B1 | 1 |
| fashion · 10 cas · 771c89e5 | P0 | 1 |
| maison · 10 cas · 7320c39b | B1 | 1 |
| maison · 10 cas · 7320c39b | P0 | 1 |
| diy, fashion, maison · 30 cas · 9e707c90 | B1 | 1 |
| diy, fashion, maison · 30 cas · 9e707c90 | P0 | 1 |

Les écarts sont calculés dans le sens candidate moins référence. L’intervalle à 95 % rééchantillonne les mêmes familles pour les deux variantes dans chaque domaine, sur 1 000 tirages. Les faux positifs sans famille restent fixes.

| Périmètre | Candidate | Référence | Unité | Écart F1 | Familles | IC apparié à 95 % |
| --- | --- | --- | --- | --- | --- | --- |
| diy · 10 cas · ed9844e6 | P0 | B1 | Opportunités de schéma | -0,095 | 2 | [-0,200 ; 0,000] |
| diy · 10 cas · ed9844e6 | P0 | B1 | Critères | 0,000 | 2 | [0,000 ; 0,000] |
| diy · 10 cas · ed9844e6 | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| fashion · 10 cas · 771c89e5 | P0 | B1 | Opportunités de schéma | -0,190 | 2 | [-0,400 ; 0,000] |
| fashion · 10 cas · 771c89e5 | P0 | B1 | Critères | 0,143 | 2 | [0,000 ; 0,308] |
| fashion · 10 cas · 771c89e5 | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| maison · 10 cas · 7320c39b | P0 | B1 | Opportunités de schéma | -0,095 | 2 | [-0,100 ; -0,091] |
| maison · 10 cas · 7320c39b | P0 | B1 | Critères | 0,000 | 2 | [0,000 ; 0,000] |
| maison · 10 cas · 7320c39b | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| diy, fashion, maison · 30 cas · 9e707c90 | P0 | B1 | Opportunités de schéma | -0,119 | 6 | [-0,195 ; -0,047] |
| diy, fashion, maison · 30 cas · 9e707c90 | P0 | B1 | Critères | 0,049 | 6 | [0,000 ; 0,103] |
| diy, fashion, maison · 30 cas · 9e707c90 | P0 | B1 | Affectations SKU | 0,000 | 6 | [0,000 ; 0,000] |

### Scores micro

| Variante | Périmètre | Unité | VP | FP | FN | Prédits | Attendus | Précision | Rappel | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | diy · 10 cas · ed9844e6 | Opportunités de schéma | 1 | 16 | 3 | 17 | 4 | 0,059 | 0,250 | 0,095 |
| B1 | diy · 10 cas · ed9844e6 | Critères | 0 | 36 | 17 | 36 | 17 | 0,000 | 0,000 | 0,000 |
| B1 | diy · 10 cas · ed9844e6 | Affectations SKU | 0 | 4 | 58 | 4 | 58 | 0,000 | 0,000 | 0,000 |
| B1 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | 2 | 14 | 3 | 16 | 5 | 0,125 | 0,400 | 0,190 |
| B1 | fashion · 10 cas · 771c89e5 | Critères | 0 | 20 | 18 | 20 | 18 | 0,000 | 0,000 | 0,000 |
| B1 | fashion · 10 cas · 771c89e5 | Affectations SKU | 0 | 0 | 64 | 0 | 64 | 0,000 | 0,000 | 0,000 |
| B1 | maison · 10 cas · 7320c39b | Opportunités de schéma | 2 | 34 | 4 | 36 | 6 | 0,056 | 0,333 | 0,095 |
| B1 | maison · 10 cas · 7320c39b | Critères | 0 | 45 | 16 | 45 | 16 | 0,000 | 0,000 | 0,000 |
| B1 | maison · 10 cas · 7320c39b | Affectations SKU | 0 | 10 | 83 | 10 | 83 | 0,000 | 0,000 | 0,000 |
| P0 | diy · 10 cas · ed9844e6 | Opportunités de schéma | 0 | 0 | 4 | 0 | 4 | 0,000 | 0,000 | 0,000 |
| P0 | diy · 10 cas · ed9844e6 | Critères | 0 | 10 | 17 | 10 | 17 | 0,000 | 0,000 | 0,000 |
| P0 | diy · 10 cas · ed9844e6 | Affectations SKU | 0 | 0 | 58 | 0 | 58 | 0,000 | 0,000 | 0,000 |
| P0 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | 0 | 0 | 5 | 0 | 5 | 0,000 | 0,000 | 0,000 |
| P0 | fashion · 10 cas · 771c89e5 | Critères | 2 | 8 | 16 | 10 | 18 | 0,200 | 0,111 | 0,143 |
| P0 | fashion · 10 cas · 771c89e5 | Affectations SKU | 0 | 0 | 64 | 0 | 64 | 0,000 | 0,000 | 0,000 |
| P0 | maison · 10 cas · 7320c39b | Opportunités de schéma | 0 | 0 | 6 | 0 | 6 | 0,000 | 0,000 | 0,000 |
| P0 | maison · 10 cas · 7320c39b | Critères | 0 | 10 | 16 | 10 | 16 | 0,000 | 0,000 | 0,000 |
| P0 | maison · 10 cas · 7320c39b | Affectations SKU | 0 | 0 | 83 | 0 | 83 | 0,000 | 0,000 | 0,000 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | 5 | 64 | 10 | 69 | 15 | 0,072 | 0,333 | 0,119 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | 0 | 101 | 51 | 101 | 51 | 0,000 | 0,000 | 0,000 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Affectations SKU | 0 | 14 | 205 | 14 | 205 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | 0 | 0 | 15 | 0 | 15 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | 2 | 28 | 49 | 30 | 51 | 0,067 | 0,039 | 0,049 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Affectations SKU | 0 | 0 | 205 | 0 | 205 | 0,000 | 0,000 | 0,000 |

### Scores macro interdomaines

| Variante | Périmètre | Unité | Domaines actifs | Domaines moyennés | Précision | Rappel | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | 3 | 3 | 0,080 | 0,328 | 0,127 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | 3 | 3 | 0,000 | 0,000 | 0,000 |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Affectations SKU | 3 | 3 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | 3 | 3 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | 3 | 3 | 0,067 | 0,037 | 0,048 |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Affectations SKU | 3 | 3 | 0,000 | 0,000 | 0,000 |

### Résultats micro par classe

| Variante | Périmètre | Unité | Classe | VP | Prédits | Attendus | Précision | Rappel | F1 | Cible d’écart |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | diy · 10 cas · ed9844e6 | Opportunités de schéma | derivable | 0 | 2 | 1 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy · 10 cas · ed9844e6 | Opportunités de schéma | missing_attribute | 0 | 2 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy · 10 cas · ed9844e6 | Opportunités de schéma | missing_value | 1 | 13 | 1 | 0,077 | 1,000 | 0,143 | Sous le seuil |
| B1 | diy · 10 cas · ed9844e6 | Critères | covered | 0 | 26 | 10 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 10 cas · ed9844e6 | Critères | derivable | 0 | 1 | 1 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 10 cas · ed9844e6 | Critères | missing_attribute | 0 | 0 | 4 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 10 cas · ed9844e6 | Critères | missing_value | 0 | 6 | 2 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 10 cas · ed9844e6 | Critères | unresolved | 0 | 3 | 0 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | derivable | 0 | 1 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | missing_attribute | 1 | 4 | 1 | 0,250 | 1,000 | 0,400 | Sous le seuil |
| B1 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | missing_value | 1 | 11 | 2 | 0,091 | 0,500 | 0,154 | Sous le seuil |
| B1 | fashion · 10 cas · 771c89e5 | Critères | covered | 0 | 15 | 7 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 10 cas · 771c89e5 | Critères | derivable | 0 | 0 | 3 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 10 cas · 771c89e5 | Critères | missing_attribute | 0 | 1 | 3 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 10 cas · 771c89e5 | Critères | missing_value | 0 | 2 | 3 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 10 cas · 771c89e5 | Critères | unresolved | 0 | 2 | 2 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 10 cas · 7320c39b | Opportunités de schéma | derivable | 0 | 3 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | maison · 10 cas · 7320c39b | Opportunités de schéma | missing_attribute | 0 | 19 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | maison · 10 cas · 7320c39b | Opportunités de schéma | missing_value | 2 | 14 | 2 | 0,143 | 1,000 | 0,250 | Sous le seuil |
| B1 | maison · 10 cas · 7320c39b | Critères | covered | 0 | 27 | 5 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 10 cas · 7320c39b | Critères | derivable | 0 | 0 | 4 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 10 cas · 7320c39b | Critères | missing_attribute | 0 | 8 | 5 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 10 cas · 7320c39b | Critères | missing_value | 0 | 7 | 2 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 10 cas · 7320c39b | Critères | unresolved | 0 | 3 | 0 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 10 cas · ed9844e6 | Opportunités de schéma | derivable | 0 | 0 | 1 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 10 cas · ed9844e6 | Opportunités de schéma | missing_attribute | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 10 cas · ed9844e6 | Opportunités de schéma | missing_value | 0 | 0 | 1 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 10 cas · ed9844e6 | Critères | covered | 0 | 0 | 10 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 10 cas · ed9844e6 | Critères | derivable | 0 | 0 | 1 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 10 cas · ed9844e6 | Critères | missing_attribute | 0 | 0 | 4 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 10 cas · ed9844e6 | Critères | missing_value | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 10 cas · ed9844e6 | Critères | unresolved | 0 | 10 | 0 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | missing_attribute | 0 | 0 | 1 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 10 cas · 771c89e5 | Opportunités de schéma | missing_value | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 10 cas · 771c89e5 | Critères | covered | 0 | 0 | 7 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 10 cas · 771c89e5 | Critères | derivable | 0 | 0 | 3 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 10 cas · 771c89e5 | Critères | missing_attribute | 0 | 0 | 3 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 10 cas · 771c89e5 | Critères | missing_value | 0 | 0 | 3 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 10 cas · 771c89e5 | Critères | unresolved | 2 | 10 | 2 | 0,200 | 1,000 | 0,333 | — |
| P0 | maison · 10 cas · 7320c39b | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 10 cas · 7320c39b | Opportunités de schéma | missing_attribute | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 10 cas · 7320c39b | Opportunités de schéma | missing_value | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 10 cas · 7320c39b | Critères | covered | 0 | 0 | 5 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 10 cas · 7320c39b | Critères | derivable | 0 | 0 | 4 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 10 cas · 7320c39b | Critères | missing_attribute | 0 | 0 | 5 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 10 cas · 7320c39b | Critères | missing_value | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 10 cas · 7320c39b | Critères | unresolved | 0 | 10 | 0 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | derivable | 0 | 6 | 5 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | missing_attribute | 1 | 25 | 5 | 0,040 | 0,200 | 0,067 | Sous le seuil |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | missing_value | 4 | 38 | 5 | 0,105 | 0,800 | 0,186 | Sous le seuil |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | covered | 0 | 68 | 22 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | derivable | 0 | 1 | 8 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | missing_attribute | 0 | 9 | 12 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | missing_value | 0 | 15 | 7 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | unresolved | 0 | 8 | 2 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | derivable | 0 | 0 | 5 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | missing_attribute | 0 | 0 | 5 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Opportunités de schéma | missing_value | 0 | 0 | 5 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | covered | 0 | 0 | 22 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | derivable | 0 | 0 | 8 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | missing_attribute | 0 | 0 | 12 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | missing_value | 0 | 0 | 7 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 30 cas · 9e707c90 | Critères | unresolved | 2 | 30 | 2 | 0,067 | 1,000 | 0,125 | — |

### Couverture et abstentions

| Variante | Domaine | Demandes | Avec sortie | Avec critère concret | Abstention seule | Critères concrets trouvés | Critères concrets attendus | Lignes d’abstention |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | diy | 10 | 10 | 0 | 3 | 0 | 17 | 3 |
| B1 | fashion | 10 | 9 | 0 | 2 | 0 | 16 | 2 |
| B1 | maison | 10 | 10 | 0 | 2 | 0 | 16 | 3 |
| P0 | diy | 10 | 10 | 0 | 10 | 0 | 17 | 10 |
| P0 | fashion | 10 | 10 | 0 | 10 | 0 | 16 | 10 |
| P0 | maison | 10 | 10 | 0 | 10 | 0 | 16 | 10 |

### Échecs et rejets

| Variante | Domaine | Erreurs déclarées | Demandes sans sortie | Paquets malformés | Doublons | Rejets par motif |
| --- | --- | --- | --- | --- | --- | --- |
| B1 | diy | 0 | 0 | — | 0 | {"assignments": {"invalid_quote": 4}, "criteria": {"invalid_quote": 33, "unexpected_fact": 3}, "opportunities": {"unexpected_fact": 16}} |
| B1 | fashion | 1 | 1 | — | 0 | {"criteria": {"invalid_quote": 18, "unexpected_fact": 2}, "opportunities": {"unexpected_fact": 14}} |
| B1 | maison | 0 | 0 | — | 0 | {"assignments": {"invalid_quote": 10}, "criteria": {"invalid_quote": 42, "unexpected_fact": 3}, "opportunities": {"unexpected_fact": 34}} |
| P0 | diy | 10 | 0 | — | 0 | {"criteria": {"unexpected_fact": 10}} |
| P0 | fashion | 10 | 0 | — | 0 | {"criteria": {"unexpected_fact": 8}} |
| P0 | maison | 10 | 0 | — | 0 | {"criteria": {"unexpected_fact": 10}} |

### Preuves et citations

| Variante | Domaine | Unité | Valides avant | Total avant | Valides après | Total après | Bloquées | Bornes exactes VP | Attendus | F1 bornes exactes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | diy | Critères | 0 | 33 | 0 | 0 | 33 | 0 | 17 | 0,000 |
| B1 | diy | Affectations SKU | 0 | 4 | 0 | 0 | 4 | 0 | 58 | 0,000 |
| B1 | fashion | Critères | 0 | 18 | 0 | 0 | 18 | 0 | 18 | 0,000 |
| B1 | fashion | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 64 | 0,000 |
| B1 | maison | Critères | 0 | 42 | 0 | 0 | 42 | 0 | 16 | 0,000 |
| B1 | maison | Affectations SKU | 0 | 10 | 0 | 0 | 10 | 0 | 83 | 0,000 |
| P0 | diy | Critères | 0 | 0 | 0 | 0 | 0 | 0 | 17 | 0,000 |
| P0 | diy | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 58 | 0,000 |
| P0 | fashion | Critères | 0 | 0 | 0 | 0 | 0 | 0 | 18 | 0,000 |
| P0 | fashion | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 64 | 0,000 |
| P0 | maison | Critères | 0 | 0 | 0 | 0 | 0 | 0 | 16 | 0,000 |
| P0 | maison | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 83 | 0,000 |

### Ressources mesurées

| Variante | Domaine | Durée (s) | CPU (s) | Mémoire de pointe (octets) | Utilisation déclarée | Autres mesures |
| --- | --- | --- | --- | --- | --- | --- |
| B1 | diy | 15,683 | 0,625 | 1390049 | {"attempts": 3, "cache_hits": 7, "failed_calls": 0, "input_tokens": 11483, "output_tokens": 790, "p50_latency_s": 4.2854991001077, "p95_latency_s": 8.057271899655461, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| B1 | fashion | 37,433 | 1,594 | 302544 | {"attempts": 10, "cache_hits": 0, "failed_calls": 0, "input_tokens": 36380, "output_tokens": 1540, "p50_latency_s": 3.0049677500501275, "p95_latency_s": 7.82099620020017, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| B1 | maison | 70,596 | 1,734 | 450649 | {"attempts": 10, "cache_hits": 0, "failed_calls": 0, "input_tokens": 41082, "output_tokens": 3716, "p50_latency_s": 6.7924649498891085, "p95_latency_s": 14.40438889991492, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| P0 | diy | 37,396 | 1,688 | 1510655 | {"attempts": 10, "cache_hits": 0, "failed_calls": 0, "input_tokens": 14867, "output_tokens": 2096, "p50_latency_s": 3.093960350146517, "p95_latency_s": 4.860314600169659, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| P0 | fashion | 34,671 | 1,656 | 378872 | {"attempts": 10, "cache_hits": 0, "failed_calls": 0, "input_tokens": 14398, "output_tokens": 1983, "p50_latency_s": 3.1204964502248913, "p95_latency_s": 4.129114199895412, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |
| P0 | maison | 40,211 | 1,953 | 297430 | {"attempts": 10, "cache_hits": 0, "failed_calls": 0, "input_tokens": 15396, "output_tokens": 2358, "p50_latency_s": 3.313041700050235, "p95_latency_s": 6.725286399945617, "reasoning_tokens": 0, "retries": 0} | {"memory_measurement": "tracemalloc peak Python allocations"} |

## Variantes sans mesure

Aucune variante sans mesure signalée dans les entrées.

## Projections

Aucune projection fournie.


Le plafond de sortie est adaptatif pour B1 et P0. Chaque appel commence avec 4 096 jetons. Un échec facturé au plafond peut donner lieu à une seule tentative de 12 288 jetons. Le journal adaptive-policy.json distingue les reçus historiques, les réponses en cache et les nouvelles dépenses. Les coûts du rapport principal correspondent aux appels de cette exécution.
