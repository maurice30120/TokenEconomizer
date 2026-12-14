# Référence TE conservée pour la comparaison (#136)

> **Lecture du 11 décembre 2026 (#155) — le titre seul, pas les mesures.** Ce titre dit ce que
> la décision du 10 décembre a retenu : le scénario principal reprend **les 277 tâches TE**
> existantes, et non les 232 du curriculum CL. Il ne dit pas que la référence est acquise : le
> manifeste TE figé et sa qualification Docker sont publiés séparément
> ([`te-workload-136`](../te-workload-136/README.md)), le contrôle négatif du grader échoue
> toujours sur `django-7530`, et le stock v2 comme la campagne restent inachevés. L'ancien
> en-tête de ce paquet nommait la référence CL comme scénario principal ; il est remplacé par
> la décision TE ci-dessous. Les inventaires et les chiffres du corps de page restent des
> preuves datées, sans valeur de critère actif ; les critères de qualification appartiennent à
> [#136](https://github.com/maurice30120/TokenEconomizer/issues/136) et
> [#158](https://github.com/maurice30120/TokenEconomizer/issues/158).

**Suite du 10 décembre 2026 :** le [manifeste TE figé et la qualification Docker](../te-workload-136/README.md)
sont publiés séparément. Le contrôle négatif du grader échoue sur `django-7530` ;
le gel de sélection ne qualifie pas l’exécution. Le texte ci-dessous décrit
l’inventaire documentaire antérieur aux essais.

Sur demande de l'utilisateur, le scénario principal reprend **les 277 tâches
de la liste TE existante, dans le même ordre**, au lieu de les remplacer par
les 232 tâches du curriculum CL. Cette décision remplace la proposition CL
initiale comme scénario principal. Aucun test ni benchmark n'a été exécuté.

## Choix principal

Le [manifeste candidat](candidate-manifest.json) reprend exactement les tableaux
`groups` de [swebench.json](../../../experiments/workloads/swebench.json).
Le fichier source TE et les paramètres produit restent inchangés.

| Projet | Tâches conservées |
| --- | ---: |
| Django | 40 |
| Matplotlib | 34 |
| scikit-learn | 60 |
| Sphinx | 44 |
| SymPy | 60 |
| xarray | 39 |
| **Total** | **277** |

Conserver les seeds 0/1/2, le même ordre pour chaque bras et chaque seed, les
quatre bras prévus (`baseline`, `inject-only`, `code-memory-only`,
`code-memory-microskills`) et la référence de cadence à cinq tâches pour les bras
apprenants. Le proposeur partagé et ses conditions natives restent la référence
([ADR-0006](../../adr/0006-product-and-benchmark-proposer-cadences.md)) ; aucune
promesse de déclenchement aux positions 5, 10 ou 15.

**Le score principal couvre toutes les tâches et tous les coûts d'apprentissage.**
La proposition d'un préfixe de découverte de 15 tâches est retirée du scénario
principal. L'état natif apprend pendant toute la séquence, depuis un état neuf
par run/projet/bras/seed. L'arbre de code repart du `base_commit` de chaque tâche ;
les patches des agents ne s'accumulent pas. Les analyses par période restent
secondaires et ne remplacent pas le résultat sur toute la liste.

## Vérification de la liste et des versions

Le manifeste fournit pour chaque tâche son rang TE exact, son `base_commit`,
son `environment_setup_commit`, la clé `version` du grader et son dataset source.
Verified est prioritaire ; le dataset complet fournit les autres tâches, selon
la même règle que l'exporteur TE existant.

Snapshots officiels épinglés :

- [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/tree/c104f840cc67f8b6eec6f759ebc8b2693d585d4a), révision `c104f840cc67f8b6eec6f759ebc8b2693d585d4a`.
- [SWE-bench complet](https://huggingface.co/datasets/princeton-nlp/SWE-bench/tree/e48e2bd1e9fecd5bbd641e9414ac59da9f2e69f6), révision `e48e2bd1e9fecd5bbd641e9414ac59da9f2e69f6`.

Les empreintes des fichiers Parquet, des lignes JSON canoniques et de la liste
TE à fins de ligne LF sont inscrites dans le manifeste. Le
[générateur documentaire](../../../experiments/scripts/inventory_swebench_cl.py)
refuse des lignes dataset différentes des snapshots épinglés. Il ne lance ni
agent ni grader. Pour reproduire les deux manifestes, exporter chaque Parquet
en JSON avec `pyarrow.parquet.read_table(path).to_pylist()`, puis utiliser la
commande de [reproduction](cl-selection-report.md#reproduction-documentaire)
avec `--curriculum`, `--verified`, `--full` et `--out-dir`. L'option réseau
`--fetch-base-files` régénère seulement l'audit des transitions CL.

## Vérification de la comparabilité historique

Garder la liste TE facilite la lecture des résultats, mais ne suffit pas à
garantir la parité complète. Le dépôt contient une ambiguïté à résoudre en
appariant les cellules de résultats : le README annonce 277 tâches, tandis que
[`SWEBENCH_INSTANCES`](../../../experiments/te_bench/workloads.py) documente
229 tâches de provenance, auxquelles le scénario courant ajoute 49 tâches et
retire `scikit-learn-14710`, soit 277. Le manifeste conserve cette liste courante
explicitement ; il ne prétend pas que chaque ancien résultat a porté sur ces
277 tâches.

Pour comparer à une ancienne cellule, vérifier sa liste réellement exécutée,
son ordre, ses versions, son agent/modèle, ses seeds, ses tentatives, ses réglages
et sa comptabilité des coûts. Une cellule à 229 tâches et une cellule à 277 ne
doivent pas être présentées comme une comparaison identique. Les résultats
anciens restent intacts. L'exclusion de `14710` et les extensions historiques
sont reportées dans le manifeste, sans nouvelle sélection de tâches.

## Place de SWE-Bench-CL

L'[analyse CL détaillée](cl-selection-report.md), son
[manifeste secondaire](cl-candidate-manifest.json), l'inventaire des différences
et l'audit de stabilité restent disponibles comme complément documentaire.
Ils portent sur les 232 tâches CL et leur ordre officiel. Ils ne constituent
pas une qualification des transitions dans l'ordre TE des 277 tâches.

L'intersection de 170 tâches reste utile pour comprendre les différences entre
les corpus ; elle ne remplace pas la liste principale et n'introduit aucun
réordonnancement. La campagne principale doit être décrite comme une campagne
sur le workload TE, et non comme une reproduction du curriculum CL officiel.

## Validation restant sous Docker

Le manifeste reste candidat : qualifier la lane native et la persistance de la
série (#137/#144), vérifier les versions et commits des anciennes cellules,
compléter les versions agent/runner/modèle/plugin et les digests d'images,
attester les unités de cadence et la parité de chaque bras, puis valider le
budget avant tout appel payant. `swebench==3.0.0` reste un candidat grader, sans
qualification de l'ensemble des 277 tâches par cet inventaire.

Compter séparément tâches, conversations terminées et cycles. Les séquences
de 34 à 60 tâches offrent de la place à plusieurs périodes d'apprentissage et
à des tâches ultérieures, sans garantir cycles, découvertes ni réutilisation.
Les mesures de saturation, validité et livraison des preuves prévues par #136
restent nécessaires ; l'audit CL les détaille. Aucune nouvelle expérience n'a
été lancée et aucun périmètre de qualification Docker n'est présumé acquis.
