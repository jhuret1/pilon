# Pilote de développement sur 30 demandes

Chaque variante a reçu les mêmes 30 demandes synthétiques, dix par domaine. Les réponses et scores des deux variantes ont été rejoués hors ligne. Le jeu contient 15 occasions distinctes d'améliorer le schéma et 205 affectations produit attendues. [Rapport comparatif](report.html)

| Variante | Propositions | Propositions exactes | Rappel | F1 micro | Affectations produit exactes |
|---|---:|---:|---:|---:|---:|
| B1, appel direct au modèle | 69 | 5 | 33,3 % | 0,119 | 0 sur 14 proposées |
| P0, chaîne native PILON | 0 | 0 | 0 % | 0 | 0 proposée |

Une réponse B1 a échoué à la validation de sortie et reste dans le dénominateur. P0 a classé les 30 demandes comme non résolues. Le modèle utilisé par les deux variantes est `openai/gpt-4o-mini-2024-07-18` sur la route OpenAI. Le coût total facturé a été de **0,0286503 USD**, dont 0,0063324 USD pour la première exécution interrompue et 0,0223179 USD pour la reprise. La reprise a réutilisé sept réponses déjà facturées.

## Diagnostic des citations

Chacun des 39 extraits cités par P0 figurait exactement une fois dans la demande source. Les positions fournies par le modèle correspondaient au texte dans un seul cas. Une fois les positions recalculées localement à partir des citations uniques, le validateur existant a accepté **29 critères sur 39**. La suite de la chaîne a produit **une proposition exacte sur 15 attendues** et **trois affectations exactes sur 205 attendues**. Cette règle a été examinée après le pilote et ce résultat exploratoire doit être confirmé sur de nouvelles demandes.

Le rapport comparatif conserve les sorties originales. Les trois commandes suivantes reproduisent les deux mesures initiales et le diagnostic à partir des réponses archivées, sans appel au fournisseur.

```powershell
python -m experiments.resumable_pilot replay --run-dir experiments/results/pilot-dev/B1
python -m experiments.resumable_pilot replay --run-dir experiments/results/pilot-dev/P0
python -m experiments.pilot_quote_audit
```
