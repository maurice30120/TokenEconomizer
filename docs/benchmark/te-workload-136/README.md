# Workload TE figé — qualification refusée au gate de grading (#136)

Décision et contrôles du **10 décembre 2026**. Aucun appel modèle payant.

Le [manifeste de sélection figé](manifest.json) conserve exactement les **277 tâches
TE**, leur ordre par dépôt, les seeds 0/1/2 et les quatre bras historiques.
Le score couvre toutes les tâches et tous les coûts d’apprentissage, sans préfixe
exclu. SWE-Bench-CL reste une analyse secondaire ; son ordre et ses 232 tâches ne
remplacent pas ce workload. L'[inventaire préalable](../swebench-cl-136/README.md)
documente les snapshots de données et les écarts historiques.

**Le workload est figé ; son exécution n’est pas qualifiée.** Le contrôle négatif
du grader échoue dès la première tâche, `django__django-7530`. Aucune exclusion,
correction des listes de tests, modification produit ou modification du score
officiel n’est introduite pour contourner ce constat.

## Résultats Docker

| Contrôle | Observation | Portée |
| --- | --- | --- |
| Liste, ordre, métadonnées et sources | 277/277, snapshots Verified et complet épinglés | Sélection figée |
| `make_test_spec` officiel, SWE-bench 3.0.0 | 277/277 scripts construits | Compatibilité des versions ; aucun test de tâche exécuté par ce préflight |
| Vibe natif sur la première tâche TE | 1 tâche, 1 conversation terminée, 0 cycle ; hooks, fold, save et export présents | Baseline seulement, provider scripté |
| Source inchangée, sans agent | 63 tests exécutés, 1 erreur ; grader `resolved=true` | **Contrôle négatif en échec** |
| Patch de référence, sans agent | 63 tests exécutés, tous passent ; grader `resolved=true` | Contrôle positif réussi |
| Tests du gel du manifeste | 10 tests réussis sous Docker | Refus des dérives d’ordre, métadonnées et empreintes |

Le [préflight](grader-preflight.json), la [preuve native](native-probe.json), les
[contrôles indépendants](grading-control.json) et la [qualification](qualification.json)
séparent les faits observés des gates encore ouverts. `resolved=true` dans ces
preuves est la sortie brute du grader, **pas une résolution obtenue par Vibe**.

## Pourquoi le grading bloque

Le patch produit par le provider scripté n’ajoute que `TE_NATIVE_PROBE.md` ;
aucun fichier source n’est modifié. Le log montre :

```text
ERROR: test_makemigrations_consistency_checks_respect_routers
Ran 63 tests
FAILED (errors=1)
```

Le `test_patch` de l’instance modifie précisément ce test. Mais le `FAIL_TO_PASS`
des deux snapshots épinglés contient seulement
`test_squashmigrations_initial_attribute`, qui passe déjà sans correction.
Le test en erreur n’est dans aucune des deux listes scorées. Le grader officiel
peut donc annoncer une résolution malgré cette erreur. Le contrôle sans agent
sur une image officielle neuve reproduit le problème ; avec le patch de référence,
les 63 tests passent. Cela établit un faux succès pour cette instance et ces
snapshots, sans extrapoler aux 276 autres tâches ni aux anciennes cellules.

Le gate d’exécution reste refusé avant les quatre bras et plusieurs cycles sur
TE. Il faut qualifier la provenance/cohérence des métadonnées de grading et
faire passer les contrôles négatif et positif sur un snapshot officiel adéquat,
sans changer silencieusement les tâches ni inventer un évaluateur corrigé.
Tout changement de snapshot ou de protocole exige un nouveau manifeste.

## Versions et reproduction

L’image de préflight est construite depuis le [Dockerfile](../../../experiments/docker/swebench-grader/Dockerfile)
et le [verrou des dépendances](../../../experiments/docker/swebench-grader/requirements.lock).
Le Python de base est épinglé par digest ; le grader est `swebench==3.0.0`.
L’image effective et ses SHA sont dans `qualification.json`. Vibe 3.2.1 utilise
son Python 3.12.12 isolé dans l’image de tâche, sans installer le grader dans
son environnement. Le probe natif utilise le runner du commit `80a0a61` et le
plugin d’empreinte `9893e4c241d4`. Le daemon est Docker 29.5.2, hôte arm64,
images officielles amd64 sous émulation ; aucun temps mesuré ici n’est comparable
à une performance native amd64.

Exporter les deux Parquet épinglés en JSON comme décrit dans l’inventaire.
Placer ces fichiers dans un répertoire ignoré du checkout, accessible au daemon
(Colima ne monte pas nécessairement `/tmp`). Aucun de ces inputs ni aucune
solution ne doit être monté dans un conteneur agent/provider.

```sh
rtk docker build -t te136-grader:3.0.0 experiments/docker/swebench-grader
rtk docker run --rm -v "$PWD:/workspace" -w /workspace te136-grader:3.0.0 \
  python experiments/scripts/qualify_te_workload.py \
  --verified experiments/.native-runs/te136-inputs/te-cl-verified.json \
  --full experiments/.native-runs/te136-inputs/te-historical-full.json \
  --out-dir docs/benchmark/te-workload-136
```

Le grader officiel consulte aussi des fichiers de requirements aux
`environment_setup_commit` épinglés : ce préflight a besoin du réseau pour ces
lectures publiques. Ce n’est aucunement un accès fournisseur modèle.

Pour reproduire le faux succès, préparer une table de grading locale contenant
la ligne dataset complète de l’instance, puis :

```sh
rtk python3 experiments/scripts/check_te_grading_control.py \
  --grading experiments/.native-runs/te136-inputs/single-grading.json \
  --instance django__django-7530 \
  --out experiments/.native-runs/te136-grading-controls \
  --grader-image <identifiant-image-consigné-dans-qualification.json>
```

Ce contrôle sort avec **code 1** : échec du gate attendu et publié, pas un test
réussi. Les tests de tâches tournent sans réseau dans l’image officielle exacte.
Les clés de réponse, scripts, logs et traces brutes restent hors git ; les preuves
publiées en donnent les SHA-256. Les dépendances sont verrouillées par version,
pas par empreinte de wheel ; comparer l’ID d’image enregistré après reconstruction.

## Limites de comparabilité et suite

- La provenance historique de 229 tâches et la liste courante de 277 ne prouvent
  pas que chaque ancienne cellule a exécuté ce corpus. Appariement requis sur les
  IDs, l’ordre, les versions, l’agent/modèle, les seeds, les tentatives et les coûts.
- Les quatre configurations natives sont déclarées dans le préflight ; seule la
  baseline a été observée sur cette première tâche TE. Aucun résultat de cadence,
  de persistance entre tâches, de reprise ou de plusieurs cycles sur TE n’est acquis.
- Les preuves antérieures sur sept tâches `requests` et un cycle ne couvrent pas
  le workload TE. L’audit de stabilité dans l’ordre CL ne couvre pas l’ordre TE.
- Les lectures du probe sont imposées ; aucune réutilisation naturelle, utilité de
  Knowledge, saturation représentative, rentabilité ou performance modèle n’est mesurée.
- Tous les coûts fournisseur sont absents : les compteurs du provider scripté ne
  permettent pas de fixer un budget Vibe. Les lanes payantes et multi-conversations
  restent à qualifier séparément.

Suite : résoudre le gate de grading, puis compléter quatre bras, persistance,
reprise et plusieurs cycles natifs sur TE ; rejouer les variantes de digest #130
à entrées identiques ; décider du périmètre et du budget avant la campagne Vibe
#133. #136 reste ouverte ; aucune autorisation de campagne n’est déduite du gel.

## Calibration

Mesures du **10 décembre 2026**, hors Docker, hors réseau, sans appel modèle payant.
Elles **ne qualifient pas le workload** et ne remplacent aucun des documents de cette
page : le gate de grading reste refusé, `django__django-7530` reste l'instance bloquante,
et aucune liste, aucun ordre ni aucun JSON n'est modifié ici.

L'audit est [`experiments/te_harness/grading_audit.py`](../../../experiments/te_harness/grading_audit.py)
(bibliothèque standard seule, aucun import de `swebench`). Il normalise les deux formes
officielles d'identifiants (unittest `nom (module.Classe)` et nœud pytest
`chemin/test_x.py::nom`, paramètres `[..]` compris), attribue chaque ligne modifiée du
`test_patch` au test qui la contient dans l'image postérieure, puis rend un verdict par
tâche : `coherent`, `metadata_inconsistent` ou `insufficient_evidence`. Une liste absente
donne `insufficient_evidence`, jamais zéro violation.

Mesure sur les **277 tâches TE**, dans l'ordre du manifeste, avec les deux exports épinglés
(`te-cl-verified.json`, `te-historical-full.json`, tous deux hors git) : en leur absence
l'audit rend `insufficient_evidence` pour chaque tâche.

| Verdict | Tâches |
| --- | --- |
| `coherent` | 251 |
| `metadata_inconsistent` | 16 |
| `insufficient_evidence` | 10 |

| Invariant | Portée | Tâches signalées |
| --- | --- | --- |
| `unscored_test_patch_test`, gate | un test que le `test_patch` **modifie** n'est dans aucune des deux listes scorées | 16 |
| `unscored_test_patch_test`, signal | idem, mais le patch ne fait qu'**ajouter** ce test (`defined`) | 11 |
| `unscored_test_patch_test`, union | | 27 (9,7 %) |
| `fail_to_pass_also_passes_to_pass` | intersection non vide des deux listes | 0 |
| `empty_fail_to_pass` | `FAIL_TO_PASS` déclaré mais vide | 0 |
| `fail_to_pass_passes_at_base` | gate, exige des statuts observés | non évalué sur 277/277 : le workload n'a aucun log ; violation sur `django__django-7530` avec les statuts du contrôle archivé |

Ce que la calibration a changé dans l'outil, et pourquoi :

- **`unscored_test_patch_test` est démotionné de gate à signal pour la seule forme
  `defined`.** Un `test_patch` qui ajoute un test voisin que le jeu de données ne score pas
  est ordinaire (les listes scorées font foi) : 11 des 27 tâches signalées ne sont que
  cela. Un test **modifié** que rien ne score est autre chose — c'est `django__django-7530`,
  où le test porteur du correctif échoue et où le grader ne le regarde jamais. Les deux
  formes restent mesurées et publiées ; seule la première refuse.
- **Découper les identifiants sur `" ("` fabrique 162 faux positifs** : cette seule règle
  signale 189 tâches sur 277 (68 %) là où l'audit en signale 27 (9,7 %). Les deux formes
  doivent être normalisées avant d'être comparées.
- **Supprimer les suffixes de paramétrisation invente des intersections** :
  `test_x[uint8]` et `test_x[float]` sont deux identifiants que le grader cherche
  séparément. Comparées sans leurs paramètres, les listes se recoupent sur 28 tâches ;
  avec, sur 0.
- **Comparer les modules par leur dernier segment fusionne deux fichiers** :
  `inline_formsets.tests` et `model_formsets.tests` deviennent un seul module. Les chemins
  sont donc comparés par suffixes.
- 10 tâches n'ont **aucun test attribuable** depuis leur `test_patch` (tables de
  paramétrisation, fichiers de configuration, docstrings) : l'invariant n'y est pas
  évalué, il n'y est pas satisfait.
- 23 tâches portent 325 entrées de listes qui ne sont pas des identifiants de test mais des
  docstrings ; elles sont comptées comme non appariables, jamais comme violations.

Reproduction, avec les deux exports en place :

```sh
python - <<'PY'
import json, sys
sys.path.insert(0, "experiments")
from te_harness.grading_audit import audit_workload
ids = [i for g in json.load(open("experiments/workloads/swebench.json"))["groups"].values() for i in g]
report = audit_workload(ids)
print(report["verdicts"], report["not_assessed_invariants"])
PY
```

## Verdict nommé du contrôle

**10 décembre 2026, hors Docker, hors réseau, sans appel modèle payant.** Cette section
s'ajoute aux précédentes : elle n'en modifie aucune affirmation, aucun JSON attesté et
aucune page générée. Elle **ne qualifie pas le workload**, et le gate de grading reste
refusé.

Le contrôle négatif/positif ne répond plus par le seul booléen `controls_passed`, qui ne
disait ni **quelle moitié** échouait ni **pourquoi**, et qui présentait le même
`resolved=true` que les métadonnées soient incohérentes ou le harnais cassé. Il rend
désormais un verdict nommé et ses raisons, décidés hors Docker par
[`experiments/te_harness/grading_control.py`](../../../experiments/te_harness/grading_control.py)
(bibliothèque standard seule, aucun `swebench` importé) :

| Verdict | Ce qu'il établit |
| --- | --- |
| `controlled` | l'arbre non modifié n'est pas résolu, le patch de référence l'est, et `grading_audit` ne viole aucun invariant |
| `metadata_inconsistent` | les listes scorées officielles ne peuvent pas exprimer le test discriminant de l'instance (`grading_audit` est délégué, jamais réimplémenté) |
| `positive_control_failed` | le patch de référence n'atteint pas `resolved=true` sur des métadonnées cohérentes |
| `harness_failed` | le run n'a produit aucune carte de statuts exploitable (log muet, ou patch non appliqué) |

La priorité est explicite et testée : `harness_failed`, puis `metadata_inconsistent` (une
liste qui ne peut pas exprimer l'instance est terminale, et un `gold` manqué l'est *à cause
d'elle*), puis `positive_control_failed`, puis `controlled`. Une donnée absente n'est jamais
un succès. Un rang que l'audit ne peut pas évaluer n'est pas publié comme cohérent : il
refuse, et sa raison nomme l'invariant non évalué (`scored_lists`, par exemple) plutôt que
de l'appeler une violation.

`control.json` gagne `verdict`, `reasons` (code, moitié, détail) et `halves` ; il conserve
`controls_passed` avec exactement son ancien sens (la conjonction « patchs appliqués,
négatif non résolu, `gold` résolu »), et il conserve toute clé déjà présente dans le
fichier de destination. C'est nécessaire : le [`grading-control.json`](grading-control.json)
publié porte trois clés qu'aucun run ne calcule (`scope`, `raw_artifacts_root`,
`artifact_sha256`), ajoutées à la main après l'unique exécution conteneur, et un re-run les
aurait effacées sans un mot. Le code de sortie, lui, ne change pas : **1** dès que le
verdict n'est pas `controlled`.

### Sur `django__django-7530`

Rejoué hors Docker sur les artefacts archivés (`reports.json`, les deux logs et
`single-grading.json`, tous gitignorés), le contrôle rend `metadata_inconsistent`, avec
trois raisons :

- `unscored_test_patch_test` — le `test_patch` modifie
  `tests/migrations/test_commands::test_makemigrations_consistency_checks_respect_routers`,
  qu'aucune des deux listes scorées ne nomme ;
- `fail_to_pass_passes_at_base` — le seul `FAIL_TO_PASS`,
  `test_squashmigrations_initial_attribute (migrations.test_commands.SquashMigrationsTests)`,
  passe déjà sur l'arbre non modifié ;
- `negative_control_resolved` — la moitié `no-fix` rapporte `resolved: true` sans aucune
  correction de source.

Le gate reste refusé, et les deux moitiés du contrôle publié restent `resolved: true` : le
verdict dit maintenant que c'est la métadonnée qui est en cause, pas le harnais.

### Ce que cette section ne prouve pas

**La lane conteneur n'a pas été rejouée.** Les artefacts de l'unique exécution du
10 décembre 2026 sont réutilisés tels quels ; cette section change **ce que le contrôle
conclut**, pas la preuve qu'il a produite. Le [`grading-control.json`](grading-control.json)
publié est donc inchangé, sans clé `verdict`, et aucun log, rapport ou `control.json`
nouveau n'entre dans git. Aucun appel modèle payant, aucun accès réseau.

Atteindre `controlled` demanderait, sans changer silencieusement les tâches ni inventer un
évaluateur corrigé : **un snapshot officiel dont les listes scorées expriment réellement
l'instance** (le `FAIL_TO_PASS` contient le test que le correctif modifie, et ce test échoue
sans le correctif), puis une exécution des deux moitiés sur ce snapshot ; **ou** une
arbitrage de mainteneur documentée, accompagnée d'un nouveau manifeste. Tant que l'un ou
l'autre n'existe pas, `django__django-7530` reste l'instance bloquante et le workload reste
figé sans être qualifié.
