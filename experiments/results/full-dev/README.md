# Comparaison des trois variantes sur le développement

Les trois variantes ont traité les **mêmes 300 demandes synthétiques**, réparties entre le bricolage, la mode et la maison. Les six familles de produits contiennent 21 améliorations de schéma distinctes et 264 affectations produit attendues. Les comparaisons utilisent l'appariement exact gelé par le protocole. Les prédictions ont été verrouillées avant leur évaluation. [Rapport complet](report.html)

| Variante | Propositions exactes / émises | Précision | Rappel | F1 micro | Affectations produit exactes / émises | Inférence facturée au développement |
|---|---:|---:|---:|---:|---:|---:|
| B0, référence lexicale locale | 6 / 9 | 66,7 % | 28,6 % | 0,400 | 28 / 57 | 0 USD |
| B1, appel direct au modèle | 11 / 250 | 4,4 % | 52,4 % | 0,081 | 0 / 235 | 0,1711785 USD |
| P0, chaîne native PILON | 0 / 0 | — | 0 % | 0,000 | 0 / 0 | 0,0946074 USD |

**B0 est la référence retenue pour le test réservé.** B1 retrouve cinq améliorations de plus et génère 239 faux positifs au total. Ses 235 affectations proposées échouent à la vérification des preuves. Sur les affectations qu'il propose, B0 obtient un F1 de 0,174 à l'échelle de la cohorte. Aucun système n'atteint les cibles de précision de 80 % et de rappel de 70 % sur chaque type d'amélioration. Aucune variante n'identifie correctement les six filtres dérivables. Les équivalences sémantiques entre formulations restent à arbitrer. [Sélection figée de B0](B0.selection.json)

Le pilote a coûté 0,0286503 USD. Le développement a ajouté 0,2657859 USD, dont les tentatives de la première exécution interrompue, pour un **total de 0,2944362 USD**. Les réponses déjà facturées du pilote ont été réutilisées. Les trois sorties B1 tronquées aux deux plafonds et dix autres erreurs de validation restent dans les 300 cas.

## Effet de la localisation des citations

Le modèle de P0 a proposé 397 critères. Pour 394 d'entre eux, la citation apparaît exactement une fois dans la demande d'origine. Seulement quatre paires de positions indiquées par le modèle désignent le bon extrait.

Nous avons rejoué la règle étudiée sur le pilote : quand une citation apparaît une seule fois à l'identique, calculer sa position dans le texte source, puis appliquer les validateurs habituels. **350 critères passent alors la validation.** La chaîne produit **5 améliorations exactes sur 5 proposées**, parmi 21 attendues, et **17 affectations produit exactes sur 17 proposées**, parmi 264 attendues. Son F1 exploratoire atteint 0,385 pour les améliorations. Ces 300 demandes incluent les 30 du pilote qui a servi au diagnostic. Ce résultat exploratoire doit encore être évalué sur des familles inédites. [Détail du rejeu](quote-audit.json)

## Reproduction hors ligne

Depuis la racine du dépôt, ces commandes rejouent les prédictions verrouillées, recalculent les scores puis vérifient la règle sur les citations d'origine. Choisir un répertoire de sortie neuf.

```powershell
python -m experiments.full_dev_score --study experiments/results/full-dev/predictions --out runtime/rejeu-comparaison-dev
python -m experiments.pilot_quote_audit --full-dev
```

Les preuves de verrouillage et les réponses brutes sont archivées dans `predictions`. Le chemin du registre budgétaire dans la copie de `study.json` est relatif au projet pour éviter de distribuer un chemin personnel. Les traces de facturation incluent l'historique de la reprise. Le jeu réservé de 600 demandes demeure fermé.
