# SWE-Bench-CL — audit des sources primaires pour #136

Inventaire documentaire du 9 décembre 2026 ; aucun agent évalué, aucun test de
benchmark exécuté. Cette note accompagne le rapport de sélection et ne qualifie
ni Docker, ni un runner, ni la rentabilité du Code Memory.

## Source épinglée

Le dépôt des auteurs est `thomasjoshi/agents-never-forget`, au commit
`74a38a90baace25635f3827ee2f98caff24b3768` consulté pour cet inventaire.
Le fichier [data/SWE-Bench-CL-Curriculum.json](https://github.com/thomasjoshi/agents-never-forget/blob/74a38a90baace25635f3827ee2f98caff24b3768/data/SWE-Bench-CL-Curriculum.json)
annonce `version=1.0.0`, `generation_date=2025-05-08T23:30:05.310462`,
8 séquences et 273 tâches. SHA-256 du blob source à fins de ligne LF (normaliser un checkout CRLF) :
`91bc39a769b6218419bd44308650e5d2c846ecd3e6f7a6c086f74a37b6db90f7`.
Les six dépôts retenus par [#136](https://github.com/maurice30120/TokenEconomizer/issues/136)
représentent 232 tâches ; Astropy et Pytest restent hors périmètre.

Le [script de construction](https://github.com/thomasjoshi/agents-never-forget/blob/74a38a90baace25635f3827ee2f98caff24b3768/scripts/SWE-Bench-CL_dataset_construction.py)
lit `princeton-nlp/SWE-bench_Verified`, split `test`, sans épingler une révision
Hugging Face. Épingler le JSON publié est donc nécessaire : réexécuter le script
aujourd'hui ne constitue pas à lui seul une reproduction de l'artefact publié.

## Ordre publié : difficulté, puis date

Le script trie d'abord les issues par date pour construire l'historique de
fichiers. Pour construire les séquences, il trie ensuite chaque groupe de
difficulté par `created_at`, concatène les niveaux 1, 2, 3, 4 et conserve les
50 premières tâches au maximum. L'ordre effectif est donc **difficulté puis
date**, et non une chronologie globale. `sequence_position` enregistre cet ordre.
Référence : script de construction, lignes 198–225 et 252–258.

L'audit du JSON épinglé compte les retours en arrière de date entre deux tâches
adjacentes dans l'ordre publié :

| Dépôt | Tâches | Retours de date | Commits initiaux distincts |
| --- | ---: | ---: | ---: |
| django/django | 50 | 0 | 50 |
| sympy/sympy | 50 | 1 | 50 |
| sphinx-doc/sphinx | 44 | 3 | 44 |
| matplotlib/matplotlib | 34 | 1 | 34 |
| scikit-learn/scikit-learn | 32 | 2 | 32 |
| pydata/xarray | 22 | 2 | 22 |

Conserver cet ordre préserve le curriculum publié. Un tri strictement
chronologique constituerait une variante explicitement distincte ; conserver
les deux rangs dans le manifeste rend l'écart vérifiable. Une date d'issue
n'établit pas l'ascendance des commits : celle-ci exige un audit Git séparé.

## Dépendances : signal de chevauchement, pas prérequis

Le script extrait `modified_files` des en-têtes `diff --git` du patch de référence.
Il étiquette comme dépendances toutes les issues antérieures par date ayant
modifié le même chemin. Ce calcul précède le plafonnement à 50 et le tri final
par difficulté (script, lignes 67–118). Il ne prouve ni dépendance causale, ni
stabilité du contenu, ni réutilisation future par un agent.

L'audit compte des arêtes vers des IDs hors séquence et des arêtes vers une
position ultérieure du curriculum :

| Dépôt | Arêtes hors séquence | Arêtes vers une position ultérieure |
| --- | ---: | ---: |
| django/django | 25 | 0 |
| sympy/sympy | 3 | 8 |
| sphinx-doc/sphinx | 0 | 21 |
| matplotlib/matplotlib | 0 | 6 |
| scikit-learn/scikit-learn | 0 | 1 |
| pydata/xarray | 0 | 4 |

Ces nombres comptent des arêtes, pas des tâches. Une coupure supplémentaire,
par exemple l'intersection historique, nécessite de recalculer la disponibilité
des prédécesseurs. Les dépendances et chemins dérivés des solutions sont des
métadonnées d'audit réservées au sélectionneur ; ils ne doivent pas être injectés
dans le contexte de résolution.

## Révisions et continuité

Chaque tâche du JSON possède son propre `base_commit`. Le
[runner de référence](https://github.com/thomasjoshi/agents-never-forget/blob/74a38a90baace25635f3827ee2f98caff24b3768/eval_v3_swe-agent/eval_procedure.py#L148)
réinitialise et nettoie le dépôt à ce commit ; la boucle d'évaluation trie les
tâches par `sequence_position` puis appelle cette préparation pour chaque tâche
(lignes 2343–2410). Les patches produits par l'agent ne s'accumulent donc pas
automatiquement dans un arbre de code continu. L'état apprenant persistant doit
être distingué de l'arbre de travail réinitialisé.

Le JSON CL expose `instance_id`, `repo`, `base_commit`, `created_at` et
`difficulty`, mais pas `version` ni `environment_setup_commit`. Ces champs doivent
être réhydratés depuis un dataset SWE-Bench épinglé avant exécution ; ne pas
déduire une version d'environnement de la seule date ou de l'ID. Vérifier
l'égalité des commits initiaux et des métadonnées de grading pour les tâches
communes, pas seulement l'égalité des IDs.

## Apprentissage, évaluation et limites

Le [papier des auteurs, sections 6–9](https://arxiv.org/html/2507.00014v1#S6)
décrit une mémoire FAISS et des métriques de rétention nécessitant de réévaluer
des tâches déjà vues. Ce cadre proposé n'est pas le protocole natif de
TokenEconomizer. Un passage unique ordonné peut mesurer résolution et coût sur
des tâches nouvelles ; il ne suffit pas pour revendiquer des scores d'oubli ou
de transfert arrière. Les répétitions éventuellement nécessaires doivent être
budgétées séparément et isolées de l'apprentissage.

Pour #136, garder les quatre bras historiques et le plugin natif ; ne pas
importer la mémoire FAISS, les outils ou la politique de tentatives de référence.
Une coupure découverte/évaluation doit annoncer si l'apprentissage continue en
évaluation. Un suffixe avec apprentissage continu mesure une trajectoire en
ligne ; un suffixe à état gelé mesure une autre question. Les comparer comme
une seule expérience serait ambigu.

Selon [#136](https://github.com/maurice30120/TokenEconomizer/issues/136) et
[ADR-0006](../adr/0006-product-and-benchmark-proposer-cadences.md), conserver le
réglage benchmark historique à 5 tâches pour les trois bras apprenants standard,
avec les conditions natives du premier déclenchement. La longueur permet
d'observer plusieurs occasions d'apprentissage et des tâches suivantes ; elle
ne garantit ni un appel aux positions 5/10/15, ni des cartes admises, ni leur
utilité. Publier tâches, conversations et cycles réellement observés séparément.

La qualification agent/runner/workload, la persistance inter-tâches, le grader
épinglé, les lectures et preuves réellement réutilisées, la saturation du digest,
la comparabilité et le budget restent des gates expérimentaux sous Docker
(#137). Le seul inventaire de fichiers touchés ne prouve pas qu'un fichier a été
lu, conservé dans le Code Memory ou utile à une tâche ultérieure.
