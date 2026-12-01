# Étude expérimentale de PILON

Sur les **300 demandes de développement**, la référence lexicale B0 obtient un F1 micro de **0,400** pour les améliorations de schéma, devant l'appel direct B1 (**0,081**) et la chaîne native P0 (**0,000**). B1 retrouve 11 améliorations sur les 21 attendues et émet 239 faux positifs. Le rejeu exploratoire de P0 avec localisation des citations retrouve cinq améliorations sur cinq proposées. Le jeu réservé de 600 demandes reste fermé. [Comparaison et diagnostic](results/full-dev/README.md) · [Rapport des trois variantes](results/full-dev/report.html)

## Corpus et unités d’évaluation

Les trois catalogues synthétiques couvrent le bricolage en anglais, la mode en anglais et la maison en français. Chacun comprend 100 SKU et 300 demandes. Le découpage par familles réserve 100 demandes par domaine au développement et 200 au test, soit **900 demandes et 300 SKU** au total. Le pilote de 30 demandes est un sous-ensemble du développement. Un jeu *silver* distinct contient 30 demandes supplémentaires. [Protocole](protocol.json)

Un critère est une contrainte exprimée dans une demande. Une opportunité regroupe dans une famille les critères qui appellent la même évolution de schéma. Une affectation associe un SKU, une clé et une valeur à une preuve produit. Regrouper dix demandes similaires peut donc révéler une opportunité unique. En extraire des valeurs pour dix produits exige des preuves pour chacun.

Le rapport évalue les identités canoniques exactes, avec un appariement un à un. Il présente les VP, FP et FN, le micro groupé, le macro à poids égal par domaine, les résultats par classe, la couverture et les rejets. L’adjudication sémantique à l’aveugle demeure distincte. Un coût d’API nul pour B0 laisse à mesurer le coût de la machine et de la revue humaine.

| Évaluation sur développement | Résultat observé | Périmètre |
|---|---|---|
| B0, opportunités de schéma | F1 micro de 0,400 | 300 demandes, trois domaines |
| B0, affectations SKU | F1 micro de 0,174 | Mêmes demandes et catalogues |
| Recherche lexicale / E5 / hybride, cinq passages maximum | 39 / 63 / 73 passages pertinents retrouvés sur 264 | 21 opportunités fournies par l’oracle, six familles |

La recherche hybride a retrouvé au moins une preuve pour 20 des 21 opportunités, contre 11 avec la recherche lexicale. Chaque méthode recevait la même opportunité et les mêmes documents admissibles. Ce test isole le classement des passages. La découverte des opportunités, l’extraction des valeurs en aval et le F1 du pipeline P2 complet demandent une évaluation supplémentaire. Les mesures de temps proviennent d’une machine CPU, avec un index partagé entre certaines passes. [Résultats et protocole de recherche](results/retrieval-dev/README.md)

### Audit des formulations

Deux annotations machine procéduralement indépendantes, issues d’une même famille de modèles, s’accordent sur la classe des 414 clauses distinctes de l’audit. Sur **376 paraphrases**, 368 sont fidèles, 4 modifient l’intention et 4 restent contestées. L’analyse primaire conserve les **28 demandes gelées concernées**. Dans le jeu *silver*, l’arbitrage a résolu 28 demandes sur 30. Les deux litiges restent documentés et le *silver* reste hors des scores oracle. Cet audit renseigne la cohérence du jeu synthétique. La validation sur demande réelle, la valeur commerciale et le gain de conversion exigent des données indépendantes. [Manifeste d’audit](manifests/annotation-audit.json)

## Vérifier et rejouer

Depuis la racine du dépôt livré dans le bundle Git, installer le projet selon les instructions du dépôt. Sous PowerShell, les commandes suivantes vérifient les entrées publiques, recalculent B0 dans un nouveau répertoire, rejouent cette exécution puis exportent les résultats. Utiliser des destinations neuves pour une autre reproduction.

```powershell
$env:PYTHONPATH = "src"
python -m experiments.campaign verify
python -m experiments.campaign run --arm B0 --scope dev --out runtime/b0-reproduction
python -m experiments.campaign replay --run-dir runtime/b0-reproduction
python -m experiments.campaign report --run-dir runtime/b0-reproduction --out runtime/b0-rapport
python -m experiments.retrieval_study --replay
```

Le dernier rejeu vérifie les classements de passages publiés sans charger E5. Pour reproduire l’inférence CPU, fournir le snapshot local et créer un nouvel index. Les versions et l’empreinte sont documentées dans le rapport de recherche. [Dépendances de l’étude](requirements-study.txt) · [Snapshot et mesures CPU](results/retrieval-dev/README.md)

L’intégration LangExtract a été testée avec la version 1.7.1. La qualité d’extraction live de P1 reste à mesurer. La recherche multilingue a utilisé le snapshot E5 gelé référencé dans les dépendances. Les variantes B2/P3 de regroupement thématique prévoient BERTopic, UMAP et HDBSCAN. Aucun résultat de ces variantes ne figure dans les mesures publiées.

## Pilote OpenRouter sous Windows

Depuis la racine, `.\run-openrouter-pilot.cmd` prépare le plan hors ligne. Pour exécuter le pilote avec les identifiants du compte configuré, lancer une seule commande.

```powershell
.\run-openrouter-pilot.cmd --execute
```

Le sélecteur du pilote cible `openai/gpt-4o-mini-2024-07-18` sur la route **OpenAI**. Le plafond de campagne est **7 USD** d'inférence cumulée. Le plafond de décaissement est **10 EUR**, frais et conversion compris. Le pilote a coûté 0,0286503 USD, première tentative comprise. B1 retrouve cinq des quinze opportunités attendues et émet 64 faux positifs. P0 s'abstient sur les trente demandes. [Résultats et diagnostic des citations](results/pilot-dev/README.md)

La commande réutilise les réponses valides déjà enregistrées. Une réponse facturée qui atteint la limite de 4 096 jetons et satisfait les contrôles du journal peut être réessayée une fois à 12 288 jetons. Le rapport comptabilise la nouvelle exécution. Le fichier `adaptive-policy.json` permet de rapprocher ses dépenses des facturations antérieures. Le chiffrage livré dans `results/pilot-plan` correspond au plan initial à 4 096 jetons.

## Comparaison complète

Avec le registre budgétaire local et les sorties complètes du pilote, `python -m experiments.dev_after_pilot` vérifie les reçus et prépare la comparaison B0, B1 et P0 sur le développement. La projection initiale est de 0,286503 USD pour les trois variantes. `python -m experiments.dev_after_pilot --execute` exécute la comparaison, verrouille les prédictions puis produit le rapport. Si plusieurs pilotes sont disponibles, désigner celui qui finance la comparaison avec `--pilot CHEMIN_PILOTE`.

Le 58ᵉ cas de B1 en bricolage a atteint les plafonds de 4 096 et 12 288 jetons lors de la première tentative de développement. Les deux reçus comportaient le motif `length`. L’exécution révisée consigne un échec `OutputLimitExhausted` lorsqu’elle vérifie ces deux reçus pour une même demande. La demande reste dans la cohorte avec zéro prédiction. La règle s’applique à B1 et P0. Une facturation indéterminée ou une erreur de transport suspend toujours l’étude. Le répertoire `development-v2` conserve le lien avec les tentatives antérieures et intègre leurs frais au rapport. Le pilote initial et ses scores restent archivés.

Pour afficher le nombre de cas sans appeler de modèle, lancer `python -m experiments.full_study plan --split dev` ou `python -m experiments.full_study plan --split heldout`. Les variantes retenues partagent les mêmes 300 demandes en développement puis les mêmes 600 demandes au test.

1. Exporter le développement avec `python -m experiments.full_study export-dev --out runtime/dev-visible`. Après le pilote, utiliser `full_study select` pour figer chaque variante avec son rapport et ses paramètres. Pour B1 et P0 évalués avec le lanceur Windows, sélectionner `--adaptive`.
2. Exécuter `full_study predict --split dev` sur les entrées visibles avec toutes les sélections retenues. Pour les variantes payantes, fournir le répertoire pilote de chacune, le registre budgétaire commun, et `--cache-mode warm` pour reproduire le pilote adaptatif. Les options exactes figurent dans `python -m experiments.full_study predict --help`.
3. Évaluer les prédictions verrouillées avec `python -m experiments.full_dev_score --study CHEMIN_ETUDE_DEV --out CHEMIN_RAPPORT_DEV`. Figer ensuite chaque variante retenue pour le test avec `full_study select` et le rapport de développement complet.

## Garde du test réservé

L’archive chiffrée `benchmarks/holdout-v3.aes.json` accompagne la branche. La clé de garde `runtime/study-custodian/holdout.key` doit être transférée séparément au responsable de l’évaluation. La clé d’API OpenRouter a un usage distinct. La procédure ci-dessous nécessite une copie de travail et un compte de prédiction séparés ayant accès uniquement aux entrées gelées et au code de prédiction. La session d’élaboration de ce dépôt ne démontre pas à elle seule une isolation du système d’exploitation.

1. Figer la sélection et les paramètres à partir du développement, avant l’ouverture du test. Le responsable de la garde conserve l’archive et sa clé, puis exporte les seules entrées de prédiction avec `python -m experiments.custody export-inputs --key-file runtime/study-custodian/holdout.key --out CHEMIN_ENTREES`.
2. Transférer les entrées au compte de prédiction. Lancer `python -m experiments.full_study predict --split heldout` avec cet export et toutes les sélections figées. La commande vérifie la cohorte puis écrit un fichier `predictions.lock.json` pour chaque variante.
3. Renvoyer les sorties verrouillées et leur manifeste au responsable de la garde. Évaluer une fois avec `python -m experiments.custody score --lock CHEMIN_VERROU --key-file runtime/study-custodian/holdout.key --out CHEMIN_RESULTATS`. Consigner les scores dans un rapport de test séparé.

La famille produit est l’unité de séparation entre développement et test. Des passages retrouvés grâce à un candidat oracle ou des paraphrases apparentées dans une famille de développement donnent peu d’information sur des familles inédites.
