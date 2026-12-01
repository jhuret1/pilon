# Évaluation expérimentale de PILON

9 exécution(s) évaluée(s) sur 3 domaine(s). Les coûts correspondent à la facturation d’inférence déclarée en USD.

## Lecture des résultats

Le score exact repose sur les identités canoniques et un appariement un à un. Les équivalences sémantiques attendent une adjudication indépendante à l’aveugle.

Le micro regroupe les vrais positifs, les prédictions et les faits attendus. Le macro donne le même poids à chaque domaine du périmètre, y compris les domaines sans fait de la classe. Le scoreur attribue zéro aux ratios de dénominateur nul.

Les scores portent sur des cas synthétiques. Un petit nombre de familles ou d’opportunités limite la précision. La validité textuelle d’une citation ne suffit pas à valider son interprétation.

Les fronts de Pareto comparent le F1 micro des opportunités et le coût total facturé en USD sur les mêmes cas. Le rang 1 est le premier front. Les ex æquo restent au même rang. Les coûts inconnus excluent une variante du classement.

Le protocole réserve la sélection au développement sur cas complets avec 100 % de citations acceptées valides. Les cibles par classe d’écart sont 80 % de précision et 70 % de rappel. Un rang descriptif ne constitue pas une recommandation de déploiement.

## Développement · dev · common · warm

### Opportunités et coût facturé

| Variante | Périmètre | F1 opportunités | F1 affectations | USD facturés | USD pour 1 000 demandes¹ | Coûts inconnus |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy · 100 cas · 34b1e244 | 0,250 | 0,065 | 0,000000 | 0,000000 | 0 |
| B0 | fashion · 100 cas · d2a74cf3 | 0,545 | 0,330 | 0,000000 | 0,000000 | 0 |
| B0 | maison · 100 cas · 2cb82dc5 | 0,364 | 0,105 | 0,000000 | 0,000000 | 0 |
| B1 | diy · 100 cas · 34b1e244 | 0,042 | 0,000 | 0,074164 | 0,741639 | 0 |
| B1 | fashion · 100 cas · d2a74cf3 | 0,133 | 0,000 | 0,048447 | 0,484475 | 0 |
| B1 | maison · 100 cas · 2cb82dc5 | 0,071 | 0,000 | 0,048567 | 0,485672 | 0 |
| P0 | diy · 100 cas · 34b1e244 | 0,000 | 0,000 | 0,031019 | 0,310193 | 0 |
| P0 | fashion · 100 cas · d2a74cf3 | 0,000 | 0,000 | 0,029782 | 0,297819 | 0 |
| P0 | maison · 100 cas · 2cb82dc5 | 0,000 | 0,000 | 0,033806 | 0,338063 | 0 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | 0,400 | 0,174 | 0,000000 | 0,000000 | 0 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | 0,081 | 0,000 | 0,171179 | 0,570595 | 0 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | 0,000 | 0,000 | 0,094607 | 0,315358 | 0 |

¹ Coût observé divisé par le nombre de demandes puis multiplié par 1 000. « n.d. » indique une valeur indisponible.

### Comparaisons à cas identiques

| Périmètre | Variante | Rang de Pareto |
| --- | --- | --- |
| diy · 100 cas · 34b1e244 | B0 | 1 |
| diy · 100 cas · 34b1e244 | B1 | 2 |
| diy · 100 cas · 34b1e244 | P0 | 2 |
| fashion · 100 cas · d2a74cf3 | B0 | 1 |
| fashion · 100 cas · d2a74cf3 | B1 | 2 |
| fashion · 100 cas · d2a74cf3 | P0 | 2 |
| maison · 100 cas · 2cb82dc5 | B0 | 1 |
| maison · 100 cas · 2cb82dc5 | B1 | 2 |
| maison · 100 cas · 2cb82dc5 | P0 | 2 |
| diy, fashion, maison · 300 cas · c6deebde | B0 | 1 |
| diy, fashion, maison · 300 cas · c6deebde | B1 | 2 |
| diy, fashion, maison · 300 cas · c6deebde | P0 | 2 |

Les écarts sont calculés dans le sens candidate moins référence. L’intervalle à 95 % rééchantillonne les mêmes familles pour les deux variantes dans chaque domaine, sur 1 000 tirages. Les faux positifs sans famille restent fixes.

| Périmètre | Candidate | Référence | Unité | Écart F1 | Familles | IC apparié à 95 % |
| --- | --- | --- | --- | --- | --- | --- |
| diy · 100 cas · 34b1e244 | B1 | B0 | Opportunités de schéma | -0,208 | 2 | [-0,357 ; 0,041] |
| diy · 100 cas · 34b1e244 | B1 | B0 | Critères | -0,213 | 2 | [-0,239 ; -0,188] |
| diy · 100 cas · 34b1e244 | B1 | B0 | Affectations SKU | -0,065 | 2 | [-0,115 ; 0,000] |
| diy · 100 cas · 34b1e244 | P0 | B0 | Opportunités de schéma | -0,250 | 2 | [-0,400 ; 0,000] |
| diy · 100 cas · 34b1e244 | P0 | B0 | Critères | -0,171 | 2 | [-0,193 ; -0,150] |
| diy · 100 cas · 34b1e244 | P0 | B0 | Affectations SKU | -0,065 | 2 | [-0,115 ; 0,000] |
| diy · 100 cas · 34b1e244 | P0 | B1 | Opportunités de schéma | -0,042 | 2 | [-0,043 ; -0,041] |
| diy · 100 cas · 34b1e244 | P0 | B1 | Critères | 0,042 | 2 | [0,038 ; 0,046] |
| diy · 100 cas · 34b1e244 | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| fashion · 100 cas · d2a74cf3 | B1 | B0 | Opportunités de schéma | -0,412 | 2 | [-0,524 ; -0,275] |
| fashion · 100 cas · d2a74cf3 | B1 | B0 | Critères | -0,279 | 2 | [-0,313 ; -0,244] |
| fashion · 100 cas · d2a74cf3 | B1 | B0 | Affectations SKU | -0,330 | 2 | [-0,373 ; -0,286] |
| fashion · 100 cas · d2a74cf3 | P0 | B0 | Opportunités de schéma | -0,545 | 2 | [-0,667 ; -0,400] |
| fashion · 100 cas · d2a74cf3 | P0 | B0 | Critères | -0,234 | 2 | [-0,268 ; -0,199] |
| fashion · 100 cas · d2a74cf3 | P0 | B0 | Affectations SKU | -0,330 | 2 | [-0,373 ; -0,286] |
| fashion · 100 cas · d2a74cf3 | P0 | B1 | Opportunités de schéma | -0,133 | 2 | [-0,143 ; -0,125] |
| fashion · 100 cas · d2a74cf3 | P0 | B1 | Critères | 0,046 | 2 | [0,045 ; 0,046] |
| fashion · 100 cas · d2a74cf3 | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| maison · 100 cas · 2cb82dc5 | B1 | B0 | Opportunités de schéma | -0,293 | 2 | [-0,469 ; 0,043] |
| maison · 100 cas · 2cb82dc5 | B1 | B0 | Critères | -0,230 | 2 | [-0,278 ; -0,183] |
| maison · 100 cas · 2cb82dc5 | B1 | B0 | Affectations SKU | -0,105 | 2 | [-0,194 ; 0,000] |
| maison · 100 cas · 2cb82dc5 | P0 | B0 | Opportunités de schéma | -0,364 | 2 | [-0,571 ; 0,000] |
| maison · 100 cas · 2cb82dc5 | P0 | B0 | Critères | -0,192 | 2 | [-0,240 ; -0,145] |
| maison · 100 cas · 2cb82dc5 | P0 | B0 | Affectations SKU | -0,105 | 2 | [-0,194 ; 0,000] |
| maison · 100 cas · 2cb82dc5 | P0 | B1 | Opportunités de schéma | -0,071 | 2 | [-0,103 ; -0,043] |
| maison · 100 cas · 2cb82dc5 | P0 | B1 | Critères | 0,038 | 2 | [0,038 ; 0,038] |
| maison · 100 cas · 2cb82dc5 | P0 | B1 | Affectations SKU | 0,000 | 2 | [0,000 ; 0,000] |
| diy, fashion, maison · 300 cas · c6deebde | B1 | B0 | Opportunités de schéma | -0,319 | 6 | [-0,436 ; -0,160] |
| diy, fashion, maison · 300 cas · c6deebde | B1 | B0 | Critères | -0,241 | 6 | [-0,268 ; -0,213] |
| diy, fashion, maison · 300 cas · c6deebde | B1 | B0 | Affectations SKU | -0,174 | 6 | [-0,222 ; -0,123] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B0 | Opportunités de schéma | -0,400 | 6 | [-0,529 ; -0,231] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B0 | Critères | -0,199 | 6 | [-0,226 ; -0,172] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B0 | Affectations SKU | -0,174 | 6 | [-0,222 ; -0,123] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B1 | Opportunités de schéma | -0,081 | 6 | [-0,093 ; -0,070] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B1 | Critères | 0,042 | 6 | [0,040 ; 0,043] |
| diy, fashion, maison · 300 cas · c6deebde | P0 | B1 | Affectations SKU | 0,000 | 6 | [0,000 ; 0,000] |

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
| B1 | diy · 100 cas · 34b1e244 | Opportunités de schéma | 2 | 88 | 4 | 90 | 6 | 0,022 | 0,333 | 0,042 |
| B1 | diy · 100 cas · 34b1e244 | Critères | 1 | 325 | 161 | 326 | 162 | 0,003 | 0,006 | 0,004 |
| B1 | diy · 100 cas · 34b1e244 | Affectations SKU | 0 | 9 | 80 | 9 | 80 | 0,000 | 0,000 | 0,000 |
| B1 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | 6 | 76 | 2 | 82 | 8 | 0,073 | 0,750 | 0,133 |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | 0 | 270 | 162 | 270 | 162 | 0,000 | 0,000 | 0,000 |
| B1 | fashion · 100 cas · d2a74cf3 | Affectations SKU | 0 | 145 | 94 | 145 | 94 | 0,000 | 0,000 | 0,000 |
| B1 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | 3 | 75 | 4 | 78 | 7 | 0,038 | 0,429 | 0,071 |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | 2 | 350 | 160 | 352 | 162 | 0,006 | 0,012 | 0,008 |
| B1 | maison · 100 cas · 2cb82dc5 | Affectations SKU | 0 | 81 | 90 | 81 | 90 | 0,000 | 0,000 | 0,000 |
| P0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | 0 | 0 | 6 | 0 | 6 | 0,000 | 0,000 | 0,000 |
| P0 | diy · 100 cas · 34b1e244 | Critères | 6 | 94 | 156 | 100 | 162 | 0,060 | 0,037 | 0,046 |
| P0 | diy · 100 cas · 34b1e244 | Affectations SKU | 0 | 0 | 80 | 0 | 80 | 0,000 | 0,000 | 0,000 |
| P0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | 0 | 0 | 8 | 0 | 8 | 0,000 | 0,000 | 0,000 |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | 6 | 95 | 156 | 101 | 162 | 0,059 | 0,037 | 0,046 |
| P0 | fashion · 100 cas · d2a74cf3 | Affectations SKU | 0 | 0 | 94 | 0 | 94 | 0,000 | 0,000 | 0,000 |
| P0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | 0 | 0 | 7 | 0 | 7 | 0,000 | 0,000 | 0,000 |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | 6 | 94 | 156 | 100 | 162 | 0,060 | 0,037 | 0,046 |
| P0 | maison · 100 cas · 2cb82dc5 | Affectations SKU | 0 | 0 | 90 | 0 | 90 | 0,000 | 0,000 | 0,000 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 6 | 3 | 15 | 9 | 21 | 0,667 | 0,286 | 0,400 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 98 | 217 | 388 | 315 | 486 | 0,311 | 0,202 | 0,245 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 28 | 29 | 236 | 57 | 264 | 0,491 | 0,106 | 0,174 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 11 | 239 | 10 | 250 | 21 | 0,044 | 0,524 | 0,081 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | 3 | 945 | 483 | 948 | 486 | 0,003 | 0,006 | 0,004 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 0 | 235 | 264 | 235 | 264 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 0 | 0 | 21 | 0 | 21 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 18 | 283 | 468 | 301 | 486 | 0,060 | 0,037 | 0,046 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 0 | 0 | 264 | 0 | 264 | 0,000 | 0,000 | 0,000 |

### Scores macro interdomaines

| Variante | Périmètre | Unité | Domaines actifs | Domaines moyennés | Précision | Rappel | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 3 | 3 | 0,667 | 0,276 | 0,386 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 3 | 3 | 0,311 | 0,202 | 0,245 |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 3 | 3 | 0,468 | 0,102 | 0,167 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 3 | 3 | 0,045 | 0,504 | 0,082 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | 3 | 3 | 0,003 | 0,006 | 0,004 |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 3 | 3 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | 3 | 3 | 0,000 | 0,000 | 0,000 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | 3 | 3 | 0,060 | 0,037 | 0,046 |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Affectations SKU | 3 | 3 | 0,000 | 0,000 | 0,000 |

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
| B1 | diy · 100 cas · 34b1e244 | Opportunités de schéma | derivable | 0 | 15 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_attribute | 0 | 24 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_value | 2 | 51 | 2 | 0,039 | 1,000 | 0,075 | Sous le seuil |
| B1 | diy · 100 cas · 34b1e244 | Critères | covered | 0 | 266 | 89 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 100 cas · 34b1e244 | Critères | derivable | 0 | 4 | 22 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 100 cas · 34b1e244 | Critères | missing_attribute | 0 | 3 | 30 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 100 cas · 34b1e244 | Critères | missing_value | 0 | 23 | 15 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy · 100 cas · 34b1e244 | Critères | unresolved | 1 | 30 | 6 | 0,033 | 0,167 | 0,056 | — |
| B1 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | derivable | 0 | 8 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_attribute | 2 | 16 | 2 | 0,125 | 1,000 | 0,222 | Sous le seuil |
| B1 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_value | 4 | 58 | 4 | 0,069 | 1,000 | 0,129 | Sous le seuil |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | covered | 0 | 191 | 79 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | derivable | 0 | 4 | 26 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | missing_attribute | 0 | 14 | 25 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | missing_value | 0 | 28 | 26 | 0,000 | 0,000 | 0,000 | — |
| B1 | fashion · 100 cas · d2a74cf3 | Critères | unresolved | 0 | 33 | 6 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | derivable | 0 | 9 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_attribute | 0 | 25 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_value | 3 | 44 | 3 | 0,068 | 1,000 | 0,128 | Sous le seuil |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | covered | 0 | 231 | 76 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | derivable | 0 | 5 | 33 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | missing_attribute | 0 | 27 | 28 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | missing_value | 0 | 50 | 19 | 0,000 | 0,000 | 0,000 | — |
| B1 | maison · 100 cas · 2cb82dc5 | Critères | unresolved | 2 | 39 | 6 | 0,051 | 0,333 | 0,089 | — |
| P0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_attribute | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 100 cas · 34b1e244 | Opportunités de schéma | missing_value | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy · 100 cas · 34b1e244 | Critères | covered | 0 | 0 | 89 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 100 cas · 34b1e244 | Critères | derivable | 0 | 0 | 22 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 100 cas · 34b1e244 | Critères | missing_attribute | 0 | 0 | 30 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 100 cas · 34b1e244 | Critères | missing_value | 0 | 0 | 15 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy · 100 cas · 34b1e244 | Critères | unresolved | 6 | 100 | 6 | 0,060 | 1,000 | 0,113 | — |
| P0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_attribute | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 100 cas · d2a74cf3 | Opportunités de schéma | missing_value | 0 | 0 | 4 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | covered | 0 | 0 | 79 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | derivable | 0 | 0 | 26 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | missing_attribute | 0 | 0 | 25 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | missing_value | 0 | 2 | 26 | 0,000 | 0,000 | 0,000 | — |
| P0 | fashion · 100 cas · d2a74cf3 | Critères | unresolved | 6 | 99 | 6 | 0,061 | 1,000 | 0,114 | — |
| P0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | derivable | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_attribute | 0 | 0 | 2 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 100 cas · 2cb82dc5 | Opportunités de schéma | missing_value | 0 | 0 | 3 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | covered | 0 | 0 | 76 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | derivable | 0 | 0 | 33 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | missing_attribute | 0 | 0 | 28 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | missing_value | 0 | 0 | 19 | 0,000 | 0,000 | 0,000 | — |
| P0 | maison · 100 cas · 2cb82dc5 | Critères | unresolved | 6 | 100 | 6 | 0,060 | 1,000 | 0,113 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | derivable | 0 | 0 | 6 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_attribute | 2 | 5 | 6 | 0,400 | 0,333 | 0,364 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_value | 4 | 4 | 9 | 1,000 | 0,444 | 0,615 | Sous le seuil |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | covered | 66 | 88 | 244 | 0,750 | 0,270 | 0,398 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | derivable | 0 | 0 | 81 | 0,000 | 0,000 | 0,000 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_attribute | 6 | 107 | 83 | 0,056 | 0,072 | 0,063 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_value | 12 | 12 | 60 | 1,000 | 0,200 | 0,333 | — |
| B0 | diy, fashion, maison · 300 cas · c6deebde | Critères | unresolved | 14 | 108 | 18 | 0,130 | 0,778 | 0,222 | — |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | derivable | 0 | 32 | 6 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_attribute | 2 | 65 | 6 | 0,031 | 0,333 | 0,056 | Sous le seuil |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_value | 9 | 153 | 9 | 0,059 | 1,000 | 0,111 | Sous le seuil |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | covered | 0 | 688 | 244 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | derivable | 0 | 13 | 81 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_attribute | 0 | 44 | 83 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_value | 0 | 101 | 60 | 0,000 | 0,000 | 0,000 | — |
| B1 | diy, fashion, maison · 300 cas · c6deebde | Critères | unresolved | 3 | 102 | 18 | 0,029 | 0,167 | 0,050 | — |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | derivable | 0 | 0 | 6 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_attribute | 0 | 0 | 6 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Opportunités de schéma | missing_value | 0 | 0 | 9 | 0,000 | 0,000 | 0,000 | Sous le seuil |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | covered | 0 | 0 | 244 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | derivable | 0 | 0 | 81 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_attribute | 0 | 0 | 83 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | missing_value | 0 | 2 | 60 | 0,000 | 0,000 | 0,000 | — |
| P0 | diy, fashion, maison · 300 cas · c6deebde | Critères | unresolved | 18 | 299 | 18 | 0,060 | 1,000 | 0,114 | — |

### Couverture et abstentions

| Variante | Domaine | Demandes | Avec sortie | Avec critère concret | Abstention seule | Critères concrets trouvés | Critères concrets attendus | Lignes d’abstention |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 100 | 100 | 61 | 39 | 24 | 156 | 39 |
| B0 | fashion | 100 | 100 | 60 | 40 | 31 | 156 | 40 |
| B0 | maison | 100 | 100 | 71 | 29 | 29 | 156 | 29 |
| B1 | diy | 100 | 93 | 0 | 23 | 0 | 156 | 30 |
| B1 | fashion | 100 | 97 | 0 | 24 | 0 | 156 | 33 |
| B1 | maison | 100 | 97 | 0 | 30 | 0 | 156 | 39 |
| P0 | diy | 100 | 100 | 0 | 100 | 0 | 156 | 100 |
| P0 | fashion | 100 | 100 | 2 | 98 | 0 | 156 | 99 |
| P0 | maison | 100 | 100 | 0 | 100 | 0 | 156 | 100 |

### Échecs et rejets

| Variante | Domaine | Erreurs déclarées | Demandes sans sortie | Paquets malformés | Doublons | Rejets par motif |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 9}, "criteria": {"unexpected_fact": 76}, "opportunities": {"unexpected_fact": 1}} |
| B0 | fashion | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 2}, "criteria": {"unexpected_fact": 66}} |
| B0 | maison | 0 | 0 | — | 0 | {"assignments": {"unexpected_fact": 18}, "criteria": {"unexpected_fact": 75}, "opportunities": {"unexpected_fact": 2}} |
| B1 | diy | 7 | 7 | — | 0 | {"assignments": {"invalid_quote": 9}, "criteria": {"invalid_key": 3, "invalid_quote": 293, "unexpected_fact": 29}, "opportunities": {"unexpected_fact": 88}} |
| B1 | fashion | 3 | 3 | — | 0 | {"assignments": {"invalid_quote": 143, "wrong_product": 2}, "criteria": {"invalid_key": 7, "invalid_quote": 230, "unexpected_fact": 33}, "opportunities": {"unexpected_fact": 76}} |
| B1 | maison | 3 | 3 | — | 0 | {"assignments": {"invalid_quote": 81}, "criteria": {"invalid_key": 3, "invalid_quote": 310, "unexpected_fact": 37}, "opportunities": {"unexpected_fact": 75}} |
| P0 | diy | 99 | 0 | — | 0 | {"criteria": {"unexpected_fact": 94}} |
| P0 | fashion | 99 | 0 | — | 0 | {"criteria": {"unexpected_fact": 95}} |
| P0 | maison | 100 | 0 | — | 0 | {"criteria": {"unexpected_fact": 94}} |

### Preuves et citations

| Variante | Domaine | Unité | Valides avant | Total avant | Valides après | Total après | Bloquées | Bornes exactes VP | Attendus | F1 bornes exactes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | Critères | 66 | 66 | 66 | 66 | 0 | 0 | 162 | 0,000 |
| B0 | diy | Affectations SKU | 12 | 12 | 12 | 12 | 0 | 3 | 80 | 0,065 |
| B0 | fashion | Critères | 63 | 63 | 63 | 63 | 0 | 0 | 162 | 0,000 |
| B0 | fashion | Affectations SKU | 21 | 21 | 21 | 21 | 0 | 19 | 94 | 0,330 |
| B0 | maison | Critères | 78 | 78 | 78 | 78 | 0 | 0 | 162 | 0,000 |
| B0 | maison | Affectations SKU | 24 | 24 | 24 | 24 | 0 | 6 | 90 | 0,105 |
| B1 | diy | Critères | 0 | 296 | 0 | 0 | 296 | 0 | 162 | 0,000 |
| B1 | diy | Affectations SKU | 0 | 9 | 0 | 0 | 9 | 0 | 80 | 0,000 |
| B1 | fashion | Critères | 0 | 237 | 0 | 0 | 237 | 0 | 162 | 0,000 |
| B1 | fashion | Affectations SKU | 0 | 145 | 0 | 0 | 145 | 0 | 94 | 0,000 |
| B1 | maison | Critères | 0 | 313 | 0 | 0 | 313 | 0 | 162 | 0,000 |
| B1 | maison | Affectations SKU | 0 | 81 | 0 | 0 | 81 | 0 | 90 | 0,000 |
| P0 | diy | Critères | 0 | 0 | 0 | 0 | 0 | 1 | 162 | 0,008 |
| P0 | diy | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 80 | 0,000 |
| P0 | fashion | Critères | 2 | 2 | 2 | 2 | 0 | 0 | 162 | 0,000 |
| P0 | fashion | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 94 | 0,000 |
| P0 | maison | Critères | 0 | 0 | 0 | 0 | 0 | 0 | 162 | 0,000 |
| P0 | maison | Affectations SKU | 0 | 0 | 0 | 0 | 0 | 0 | 90 | 0,000 |

### Ressources mesurées

| Variante | Domaine | Durée (s) | CPU (s) | Mémoire de pointe (octets) | Utilisation déclarée | Autres mesures |
| --- | --- | --- | --- | --- | --- | --- |
| B0 | diy | 0,061 | 0,062 | n.d. | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| B0 | fashion | 0,055 | 0,047 | n.d. | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| B0 | maison | 0,080 | 0,062 | n.d. | {"attempts": 0, "cache_hits": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "p50_latency_s": null, "p95_latency_s": null, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| B1 | diy | 1255,935 | 15,266 | n.d. | {"attempts": 94, "cache_hits": 67, "failed_calls": 7, "input_tokens": 355362, "output_tokens": 73118, "p50_latency_s": 3.61483610002324, "p95_latency_s": 64.12884900020435, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 2} |
| B1 | fashion | 651,571 | 14,094 | n.d. | {"attempts": 92, "cache_hits": 10, "failed_calls": 2, "input_tokens": 334839, "output_tokens": 33420, "p50_latency_s": 3.599834799999371, "p95_latency_s": 14.792390799615532, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| B1 | maison | 576,268 | 14,281 | n.d. | {"attempts": 91, "cache_hits": 10, "failed_calls": 1, "input_tokens": 374257, "output_tokens": 30469, "p50_latency_s": 4.013671599794179, "p95_latency_s": 10.382939600385725, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| P0 | diy | 342,527 | 13,984 | n.d. | {"attempts": 90, "cache_hits": 10, "failed_calls": 0, "input_tokens": 133663, "output_tokens": 18283, "p50_latency_s": 3.1099756499752402, "p95_latency_s": 4.834893600083888, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| P0 | fashion | 307,315 | 13,938 | n.d. | {"attempts": 90, "cache_hits": 10, "failed_calls": 0, "input_tokens": 129774, "output_tokens": 17193, "p50_latency_s": 2.876953799976036, "p95_latency_s": 4.229516100138426, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |
| P0 | maison | 350,618 | 13,812 | n.d. | {"attempts": 90, "cache_hits": 10, "failed_calls": 0, "input_tokens": 138983, "output_tokens": 21598, "p50_latency_s": 3.441118899965659, "p95_latency_s": 5.09704149980098, "reasoning_tokens": 0, "retries": 0} | {"attempts_including_restarts": 1} |

## Variantes sans mesure

Aucune variante sans mesure signalée dans les entrées.

## Projections

Aucune projection fournie.
