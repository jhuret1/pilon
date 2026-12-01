# PILON Catalog Gaps v3 — fiche du jeu de données

Cette étude mesure la capacité à proposer une modification d'un schéma catalogue et à justifier les affectations produit correspondantes. Les données sont synthétiques. Elles servent à examiner des erreurs précises en anglais et en français. Leur distribution ne représente ni le trafic d'une enseigne, ni la prévalence réelle des catégories d'erreurs.

| Domaine | Familles dev / test | Demandes dev / test | SKU dev / test | Opportunités de schéma dev / test |
|---|---:|---:|---:|---:|
| Bricolage EN | 2 / 3 | 100 / 200 | 40 / 60 | 6 / 11 |
| Mode EN | 2 / 3 | 100 / 200 | 40 / 60 | 8 / 10 |
| Maison FR | 2 / 3 | 100 / 200 | 40 / 60 | 7 / 12 |

Une demande peut exprimer plusieurs critères. Plusieurs demandes peuvent viser la même amélioration de schéma. Les 600 demandes du test correspondent à 969 critères, 33 opportunités et 9 familles. Chaque opportunité de test représente environ trois points de rappel micro. Les résultats par domaine, sur 10 à 12 opportunités, ont une résolution encore plus faible. Les estimations d'incertitude se font par famille.

## Origine et audit

Trois rédacteurs de domaine ont conçu les faits et les situations, puis des rédacteurs de requêtes ont reçu des intentions sans la classification du catalogue. Le générateur choisit les faits catalogue et les intentions avant de réaliser le texte. Les demandes multi-critères combinent des formulations réutilisées. Certaines fiches contiennent des données absentes ou des mentions contradictoires. Une demande ne constitue pas une preuve d'affectation produit.

Deux annotateurs indépendants ont jugé les formulations à partir du texte et du schéma visible. Les 30 demandes libres supplémentaires constituent un jeu *silver* distinct. L'arbitrage conserve les désaccords. L'audit de fidélité a identifié quatre reformulations modifiant l'intention et quatre discutables. Les 28 demandes constituées à partir de ces formulations restent dans les données gelées. Une mesure de sensibilité excluant ces cas doit être publiée à part si elle est utilisée. [Résultats de l'audit](../experiments/manifests/annotation-audit.json)

## Accès et réutilisation

Chaque répertoire de développement fournit le schéma visible, les demandes, les sources produit, les faits catalogue admissibles et le diff oracle. Le manifeste identifie les fichiers par SHA-256. Les trois fichiers visibles suffisent à la prédiction. Le scoreur est exécuté séparément. [Manifeste](../experiments/manifests/corpus-v3.json)

Le paquet chiffré contient le test et les décisions d'audit. Le responsable de l'évaluation conserve sa clé séparément. Pour une évaluation indépendante, préparer les entrées visibles sur une machine ou un compte distinct de celui qui prédit. Les agents d'auteur de cette première édition partageaient le même hôte. Leur séparation reposait sur des dossiers filtrés et des contextes de travail différents. Aucun résultat de test n'a servi au développement initial. [Procédure d'évaluation](../experiments/README.md)

## Ce qui peut être publié

Le protocole, le développement, les jeux de métriques, les scripts, les résultats vérifiés et les limites forment une première publication technique. Le pilote de 30 demandes sert à vérifier les appels, les erreurs, le coût et la faisabilité. Pour un classement de test, figer les variantes et paramètres après le développement, conserver les prédictions verrouillées puis publier le rapport sur le même ensemble de 600 demandes pour chaque variante retenue. Une campagne partielle porte la taille, les identifiants et les coûts du sous-ensemble réellement exécuté.

Joindre le commit, les empreintes, les versions, les critères non résolus, les coûts constatés et les intervalles appariés par famille. Séparer les résultats du pipeline complet de la recherche sur candidats fournis et de la projection sur preuves oracle. Lors de l'ouverture des labels, archiver cette version pour les régressions et collecter un nouveau test pour les futures conclusions. Une affirmation de généralisation commerciale nécessite des données marchandes indépendantes et une revue humaine. La décision de diffusion publique et les conditions de réutilisation des données appartiennent au mainteneur.
