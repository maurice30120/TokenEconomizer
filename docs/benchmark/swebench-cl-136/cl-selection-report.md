# SWE-Bench-CL : analyse complémentaire (#136)

Cette analyse complémentaire conserve la proposition CL initiale. La décision
utilisateur donne priorité aux 277 tâches TE dans [le rapport principal](README.md).
Le préfixe de 15 tâches ci-dessous reste une variante secondaire, sans effet sur
le score principal TE.

Inventaire documentaire du 9 décembre 2026. **Candidat secondaire de 232 tâches, non gelé
et non autorisé à l'exécution.** Aucun agent, grader, test ou benchmark n'a été
exécuté pour ce travail. La validation expérimentale attend la voie Docker
qualifiée de [#137](https://github.com/maurice30120/TokenEconomizer/issues/137).

## Choix proposé

Conserver les six séquences complètes du curriculum publié, dans leur ordre
officiel. Commencer la qualification par **Matplotlib (34) et Sphinx (44)** :
leurs 78 tâches sont toutes communes à la liste historique, sans couper les
séquences CL. Django et SymPy apportent chacun 50 tâches ; xarray, avec 22,
reste la séquence la plus courte et doit être analysé séparément. Scikit-learn
reste candidat sous réserve du cas `scikit-learn__scikit-learn-14710`.

Cette sélection utilise la structure et les métadonnées des tâches, sans aucun
résultat de gain Code Memory. Elle conserve Astropy et Pytest hors périmètre et
ne change ni produit ni harnais. Elle ne démontre pas encore l'utilité du
Code Memory. Les patches de référence servent uniquement à l'audit hors contexte
agent ; ils ne sont pas inclus dans le manifeste candidat.

## Vérification 1 — intersection et différences

Comparaison automatique avec [la liste historique](../../../experiments/workloads/swebench.json).
Les listes intégrales, dans leur ordre respectif, figurent dans
[selection-inventory.json](selection-inventory.json).

| Dépôt | Historique | CL | Communs | CL seuls | Historiques seuls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Django | 40 | 50 | 18 | 32 | 22 |
| Matplotlib | 34 | 34 | 34 | 0 | 0 |
| scikit-learn | 60 | 32 | 31 | 1 | 29 |
| Sphinx | 44 | 44 | 44 | 0 | 0 |
| SymPy | 60 | 50 | 34 | 16 | 26 |
| xarray | 39 | 22 | 9 | 13 | 30 |
| **Total** | **277** | **232** | **170** | **62** | **107** |

Une intersection exclusive donnerait des séquences de 18, 34, 31, 44, 34 et
9 tâches. Avec le préfixe de découverte proposé de 15 tâches, Django n'aurait
que 3 tâches ultérieures et xarray aucune. Retirer 32/50 tâches Django ou 13/22
xarray dénaturerait davantage leur curriculum. Même SymPy perdrait 16/50 tâches
et leurs occasions d'apprentissage intermédiaires. Le candidat garde donc les
séquences complètes ; publier les scores sur les 170 tâches communes comme
analyse secondaire, sans les rejouer en sous-séquence ni les assimiler aux
résultats historiques. L'état appris dépend aussi des 62 tâches supplémentaires.

La seule tâche CL absente de l'historique scikit-learn est `14710` : la liste
historique documente un timeout du grader à 1 800 et 3 600 secondes. Son statut
est explicitement bloquant dans le manifeste. Avant gel, la qualifier sous
Docker ou faire approuver une variante de 231 tâches qui l'exclut et recalcule
positions/coupure ; aucune exclusion silencieuse ni timeout payé par défaut.

## Vérification 2 — ordre, révisions et versions

Sources et détails : [audit des sources primaires](../swebench-cl-source-notes.md).
Le [curriculum officiel épinglé](https://github.com/thomasjoshi/agents-never-forget/blob/74a38a90baace25635f3827ee2f98caff24b3768/data/SWE-Bench-CL-Curriculum.json)
est en version 1.0.0, au commit `74a38a90baace25635f3827ee2f98caff24b3768`.
Le [script des auteurs](https://github.com/thomasjoshi/agents-never-forget/blob/74a38a90baace25635f3827ee2f98caff24b3768/scripts/SWE-Bench-CL_dataset_construction.py)
trie par **difficulté puis date dans chaque difficulté**, malgré la description
chronologique du [papier](https://arxiv.org/abs/2507.00014). Le candidat conserve
ce tri et publie aussi le rang chronologique par date de création de l'issue.

| Dépôt | Retours de date adjacents | Commits initiaux distincts | Champ `version` Verified |
| --- | ---: | ---: | --- |
| Django | 0 | 50 | 2.2, 3.0, 3.1, 3.2, 4.0 |
| Matplotlib | 1 | 34 | 3.0, 3.1, 3.4–3.7 |
| scikit-learn | 2 | 32 | 0.20–0.22, 1.3 |
| Sphinx | 3 | 44 | 3.0–3.5, 4.0–4.3, 5.0–5.2, 7.1–7.2 |
| SymPy | 1 | 50 | 1.0–1.2, 1.4–1.12 |
| xarray | 2 | 22 | 0.12, 2022.03, 2022.06, 2022.09 |

Tous les 232 commits initiaux et les patches gold/test correspondent au snapshot
[Verified épinglé](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/tree/c104f840cc67f8b6eec6f759ebc8b2693d585d4a).
Les fins de ligne CRLF/LF sont normalisées pour cette comparaison. Ce snapshot
réhydrate `version` et `environment_setup_commit`, absents du JSON CL ; les deux
sont renseignés par tâche dans [cl-candidate-manifest.json](cl-candidate-manifest.json).
`version` est une clé du dataset/grader, pas un verrou de toutes les dépendances.

Un arbre initial propre est repris à chaque `base_commit` ; les patches des
agents ne s'accumulent pas. Seul l'état natif de la série persiste entre tâches.
Les dates d'issues ne prouvent pas l'ascendance des commits. L'ordre des tâches
communes diffère de l'historique pour cinq dépôts sur six (exception : Django).
L'audit ne prétend pas avoir vérifié une chaîne d'ascendance Git complète.

## Vérification 3 — modules modifiés et stabilité

Le périmètre source mesuré est **les fichiers Python hors chemins de tests dans
les patches de référence** ; tous les autres chemins du patch sont également
inventoriés. Ce ne sont ni les fichiers lus par l'agent ni ses modifications.
Les lignes changées comptent ajouts + suppressions, hors en-têtes de diff.

| Dépôt | Fichiers source distincts | Tâches à plusieurs fichiers source | Fichier le plus souvent touché | Part des tâches | Plus forte part des lignes changées |
| --- | ---: | ---: | --- | ---: | --- |
| Django | 39 | 4/50 | `django/forms/models.py` | 3/50 | `sqlite3/base.py` : 17/241 (7,1 %) |
| Matplotlib | 27 | 4/34 | `axes/_base.py` | 4/34 | `text.py` : 49/315 (15,6 %) |
| scikit-learn | 30 | 2/32 | `sklearn/base.py` (ex æquo) | 2/32 | `dict_learning.py` : 84/394 (21,3 %) |
| Sphinx | 29 | 8/44 | `sphinx/domains/python.py` | 9/44 | `autodoc/__init__.py` : 242/741 (32,7 %) |
| SymPy | 62 | 4/50 | `geometry/point.py` (ex æquo) | 3/50 | `tensorproduct.py` : 45/571 (7,9 %) |
| xarray | 13 | 5/22 | `xarray/core/dataset.py` | 5/22 | `dataset.py` : 139/396 (35,1 %) |

Les tâches portent sur des projets structurés et plusieurs modules par séquence,
mais seules **27/232** ont un patch touchant plusieurs fichiers source selon
cette définition. Ne pas les décrire toutes comme corrections multifichiers.
Sphinx et xarray présentent la concentration de lignes la plus forte ; les
conserver comme strates explicites, sans extrapoler une moyenne globale.

[base-stability-audit.json](base-stability-audit.json) compare les octets et les
déclarations AST des fichiers source touchés par la tâche précédente, à son
commit initial et à celui de la tâche suivante. Il couvre les 226 transitions
adjacentes, avec 533 snapshots distincts demandés. Une observation de fichier
est un couple chemin/transition, pas un fichier unique.

| Dépôt | Observations de fichiers | Identiques en octets | Contenu différent | Non comparables | Fichiers différents avec déclarations AST inchangées |
| --- | ---: | ---: | ---: | ---: | ---: |
| Django | 52 | 2 | 50 | 0 | 49 |
| Matplotlib | 39 | 3 | 36 | 0 | 35 |
| scikit-learn | 32 | 1 | 30 | 1 | 30 |
| Sphinx | 52 | 5 | 47 | 0 | 47 |
| SymPy | 72 | 2 | 70 | 0 | 69 |
| xarray | 25 | 2 | 23 | 0 | 23 |
| **Total** | **272** | **15** | **256** | **1** | **253** |

Le fichier `sklearn/feature_selection/_sequential.py` renvoie HTTP 404 au commit
suivant : non comparable, sans présumer suppression, renommage ou trajectoire
chronologique. Les 271 autres comparaisons ont deux snapshots disponibles.

Exemples vérifiables dans l'audit : `django/contrib/contenttypes/management/__init__.py`
reste identique entre `django-11066` et `django-11099` ; `sympy/polys/polytools.py`
entre `sympy-13757` et `sympy-13798`. À l'inverse, `django/core/paginator.py`
change entre `django-9296` et `django-10097`, tout en gardant 22 déclarations AST
identiques. Une preuve fichier entier est donc souvent fragile même lorsque
des déclarations restent inchangées.

Les noms qualifiés et les hashes de fichiers sont publiés, sans corps de code.
L'identité AST ignore les positions et le formatage, inclut corps et décorateurs,
et ne prouve pas l'équivalence sémantique ou la stabilité des dépendances.
Le parseur utilisé est CPython 3.14.5, enregistré dans l'artefact ; conserver
cette version pour reproduire exactement la classification AST.
L'audit n'observe pas les fichiers non touchés par les patches, les lectures
réelles, les preuves admises ni leur résolution par le moteur natif. Il compare
deux bases propres, pas l'arbre final modifié par l'agent à la base suivante.
Ces limites empêchent de transformer les 253 observations en taux de réutilisation.

## Vérification 4 — longueur et séparation apprentissage/évaluation

Proposition à valider avant gel : positions **1–15 en découverte**, puis
**16–N en évaluation en ligne**, avec apprentissage natif toujours actif après
chaque tâche éligible. Ce n'est pas un holdout à état gelé. Une mesure à état
gelé serait un protocole distinct à approuver, sans désactiver silencieusement
le proposeur au milieu de la comparaison historique.

| Dépôt | Découverte | Évaluation en ligne | Tâches / conversations attendues conditionnellement | Quanta nominaux de 5 tâches |
| --- | ---: | ---: | ---: | ---: |
| Django | 15 | 35 | 50 / 50 | 10 |
| Matplotlib | 15 | 19 | 34 / 34 | 6 |
| scikit-learn | 15 | 17 | 32 / 32 | 6 |
| Sphinx | 15 | 29 | 44 / 44 | 8 |
| SymPy | 15 | 35 | 50 / 50 | 10 |
| xarray | 15 | 7 | 22 / 22 | 4 |

Les quanta indiquent seulement `floor(N/5)`, **pas des cycles promis**. Le
préfixe laisse nominalement trois périodes de découverte puis au moins sept
tâches nouvelles. Le premier déclenchement et les conditions natives restent
inchangés : aucune promesse aux tâches 5, 10 ou 15. Le nombre réel de cycles est
inconnu avant exécution. Si plusieurs cycles suivis de tâches de réutilisation
ne se produisent pas, déclarer la séquence insuffisamment qualifiée ; ne pas
accélérer le proposeur pour obtenir le résultat.

Conserver les quatre bras `baseline`, `inject-only`, `code-memory-only`,
`code-memory-microskills`, les seeds 0/1/2 et l'ordre identique dans chaque bras.
Référence : cinq tâches pour les trois bras apprenants, baseline sans proposeur ;
défaut produit distinct de trois conversations terminées
([ADR-0006](../../adr/0006-product-and-benchmark-proposer-cadences.md)).
Une conversation native par tâche est une condition de qualification de la
première lane, pas une modification des tentatives. Chaque run/dépôt/bras/seed
commence avec un état neuf ; reprise uniquement explicite et vérifiée.

Publier résolution et coût net sur l'ensemble des tâches et sur le suffixe,
avec les coûts du préfixe et du proposeur dans le bilan amorti. Les 232 tâches
représentent 2 784 tentatives de tâche nominales pour quatre bras et trois seeds,
avant reprises : **ce nombre n'est ni un budget ni une autorisation**. Les tâches,
conversations terminées, cycles, cartes proposées/admises/livrées et usages
observés doivent être comptés séparément. Un passage unique ne mesure pas
l'oubli ou le transfert arrière.

## Limites de comparabilité et gates restants

L'historique de 277 mélange Verified et SWE-Bench complet, comporte des
extensions SymPy/scikit-learn et une exclusion. Il reste intact. Ni les scores
globaux ni les sous-ensembles communs après un curriculum différent ne sont
directement comparables aux anciens scores. Comparer les quatre bras par
tâche/seed dans la nouvelle campagne, avec la même chaîne d'exécution qualifiée.

Le manifeste épingle le curriculum, Verified, les tâches, les deux rangs, les
commits et les versions d'environnement. `swebench==3.0.0` est le **candidat**
grader repris de la [qualification native existante](../swebench-native-qualification.md),
pas une qualification des 232 tâches. Les versions agent/runner/modèle/plugin,
les digests immuables des images, les réglages effectifs et le budget restent
à compléter avant gel. Aucun tag d'image `latest` ne vaut verrou de version.

Sous Docker, attester persistance et isolation de la série (#144), absence de
double apprentissage/injection, fin du fold/export avant nettoyage, règles de
tentative natives et séparation agent/grader. Ne monter ni cet audit gold ni
le curriculum complet contenant les solutions dans le contexte agent.

Mesures requises par #136 : saturation du digest par session/cycle (code avant
et après rétention, commentaires/chemins/refs séparés, plafond 16 000 caractères),
observations/symboles écartés et motifs, preuves écartées encore valides au moment
du cycle sans fuite future (N/A motivé sinon), concentration par fichier,
agrégats et extrêmes. Distinguer saturation et prompt après déduplication.
Compter preuves fichier/symbole proposées, admises, refusées, valides et livrées,
lectures intégrales/partielles et symboles effectivement résolubles ; archiver
hors git digests/propositions exacts. Ces mesures n'existent pas dans cet inventaire.

## Reproduction documentaire

Le [générateur](../../../experiments/scripts/inventory_swebench_cl.py) ne lance
aucun test ni benchmark. Télécharger le curriculum au commit indiqué et le
Parquet Verified au SHA indiqué ; exporter ce dernier en JSON via
`pyarrow.parquet.read_table(path).to_pylist()`, puis :

```sh
rtk python3 experiments/scripts/inventory_swebench_cl.py \
  --curriculum /tmp/agents-never-forget/data/SWE-Bench-CL-Curriculum.json \
  --verified /tmp/verified-rows.json \
  --full /tmp/full-rows.json \
  --out-dir /tmp/cl-inventory --fetch-base-files
```

Le générateur refuse un curriculum ou des lignes Verified différents des
snapshots épinglés. SHA-256 du curriculum à fins de ligne LF (normaliser un checkout CRLF) :
`91bc39a769b6218419bd44308650e5d2c846ecd3e6f7a6c086f74a37b6db90f7` ;
Parquet : `a45b1fe4e2f0c8390b2b2938ac83e92ed5979000856808f3679c07812e9e6dcd`.
Sans `--fetch-base-files`, seule l'analyse locale des métadonnées est régénérée ;
l'audit de stabilité existant n'est pas remplacé. Avec cette option, seules des
lectures HTTPS des sources publiques aux commits exacts sont réalisées. Utiliser
un magasin CA valide ; ne pas désactiver la vérification TLS. Les erreurs sont
conservées comme données manquantes, jamais interprétées comme stabilité.

Contrôles de cohérence documentaire du complément CL réalisés : 232 IDs uniques, positions
consécutives dans chaque séquence, 15 tâches de préfixe par dépôt, versions et
commits d'environnement tous présents, 170 IDs communs, 226 transitions et
272 observations de fichiers ; absence de patches/dépendances gold dans le
manifeste et liens locaux résolus. Aucun test expérimental exécuté.
