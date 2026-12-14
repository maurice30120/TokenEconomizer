# Django, dix tâches et six cartes sur des tests (#122)

**La concentration est certaine à l’admission. Son origine reste indéterminée.**
Les six cartes du stock final citent dix symboles distincts de
`tests/queries/test_qs_combinators.py`. Toutes leurs sources remontent à la
deuxième tâche, 10554. Aucune carte n’a été livrée sur la série.

Diagnostic du 14 décembre sur la série de développement du 13 décembre 2026
(Vibe, Django, `knowledge-only`, graine 0, cadence 5, une tentative attestée
par tâche). La série est hors campagne qualifiée. Les empreintes des douze
entrées sont dans le [rapport](report.json). Elles identifient les fichiers
locaux sans attester le SHA du moteur ni remplacer la référence TE de #160.

## Ce que les traces permettent de compter

| Position et tâche | Appels directs à read_file sous django/ | Propositions | Admissions | Refus | Cartes livrées |
|---|---:|---:|---:|---:|---:|
| 1 · 10097 | 0 | 0 | 0 | 0 | 0 |
| 2 · 10554 | 5 | 0 | 0 | 0 | 0 |
| 3 · 10880 | 1 | 0 | 0 | 0 | 0 |
| 4 · 10914 | 0 | 4 | 4 | 0 | 0 |
| 5 · 10973 | 1 | 0 | 0 | 0 | 0 |
| 6 · 10999 | 1 | 0 | 0 | 0 | 0 |
| 7 · 11066 | 1 | 0 | 0 | 0 | 0 |
| 8 · 11087 | 0 | 0 | 0 | 0 | 0 |
| 9 · 11095 | 0 | 4 | 2 | 2 | 0 |
| 10 · 7530 | 0 | 0 | 0 | 0 | 0 |

- **Lectures.** Les neuf appels directs à `file_system.read_file` visent la
  production. Sur 10554, les appels 3, 7 et 8 visent `query.py`, puis les
  commandes 25 et 32 affichent des plages du fichier de tests avec `sed`,
  puis les appels 39 et 41 visent `query.py` et `compiler.py`. Les positions
  comptent tous les blocs `tool_use` à partir de 1. Le champ `bash_mentions`
  relève le nom littéral du fichier dans les commandes, y compris les copies
  et restaurations. Ni ces mentions ni les demandes directes ne mesurent les
  déclarations effectivement vues. Les appels imbriqués ne sont pas dépliés.
- **Capture et rétention.** Les index de capture ont été purgés. Les deux
  digests présentés au proposeur manquent. La seule fenêtre conservée couvre
  les positions 3 à 10. Son unique unité vient de 7530 et contient
  `MakeMigrationsTests.test_failing_migration` dans `tests/migrations/test_commands.py`.
  Elle arrive après les deux générations. La source des six cartes était
  encore dans la fenêtre à la position 9 et en est sortie à la position 10.
- **Propositions et admissions.** Les deux passages ont consommé 28 312,653
  puis 32 604,667 jetons selon le registre. Les quatre premières admissions
  et les deux suivantes concernent les tests. Les deux refus
  `not-in-final-root` ne donnent aucun chemin. La part des propositions
  portant sur des tests est donc d’au moins 6/8. Impossible d’attribuer
  les deux refus à la production.
- **Livraison.** Le compteur par tâche reste nul, y compris après les quatre
  premières admissions. Cela ne mesure pas l’utilité des cartes si elles
  avaient été livrées.

**Décision proposée.** Conserver la sélection et le prompt actuels. Pour
départager capture, plafond et choix du proposeur, conserver sur une série
autorisée l’index avant purge, les unités ordonnées avant et après rétention
à chaque cycle et les références des candidats refusés. Comparer les mêmes
preuves par tentative, chemin, symbole et version. Ces données manquent pour
imputer une perte au premier dépassement de 16 000 caractères.

## Reproduction hors ligne

Depuis la racine du dépôt, définir `SERIES` sur le répertoire absolu
`results-c10/knowledge-only--development/django_s0` conservé hors Git.
L’[audit](../../../experiments/scripts/audit_django_122.py) utilise uniquement
la bibliothèque standard. L’image locale utilisée ici est `te-188-symbolic`.

```sh
docker run --rm --network none --read-only \
  -v "$PWD/experiments/scripts/audit_django_122.py:/audit.py:ro" \
  -v "$SERIES:/series:ro" --entrypoint python3 te-188-symbolic /audit.py /series \
  > /tmp/django-122.json
cmp /tmp/django-122.json docs/benchmark/django-122/report.json
```
