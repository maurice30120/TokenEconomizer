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

## Investigation de provenance du grading (#136)

[`provenance.json`](provenance.json) documente l'enquête sur l'incohérence des
métadonnées officielles pour `django__django-7530` dans les snapshots épinglés.

| Vérification | Résultat | Portée |
| --- | --- | --- |
| Téléchargement Docker des Parquet depuis révisions HF épinglées | Empreintes octets et lignes canoniques correspondent exactement à l'inventaire existant | Exclut la corruption d'export locale pour cette observation ; ne pas généraliser aux autres tâches ni aux snapshots ultérieurs |
| Rejeu du parser officiel SWE-bench 3.0.0 sur les logs archivés | Détecte ERROR sur le contrôle négatif et PASSED sur le gold pour `test_makemigrations_consistency_checks_respect_routers` | Ce test n'est dans aucune des deux listes notées ; `FAIL_TO_PASS` (`test_squashmigrations_initial_attribute`) passe sur les deux ; conserve le score officiel inchangé |
| Vérification de l'image Docker | SHA correspond, arbre git propre, diff vide | `843450ff83f4...27f4` ; ne pas confondre égalité des SHA et égalité de l'arbre |
| Contrôles des artefacts de grading | 7/7 artefacts archivés correspondent à `grading-control.json` publié ; 10 tests de qualification passent | Aucune modification de code de comportement nécessaire |

**Conclusion** : incohérence externe des métadonnées officielles confirmée pour ces lignes épinglées ; aucune preuve de correction locale n'est établie. Le score officiel et le manifeste figé restent inchangés.

**Décision requise** : il faut qualifier la provenance/cohérence des métadonnées de grading **avant** toute modification de métadonnées ou de protocole. Tout changement de snapshot ou de protocole exige un nouveau manifeste avec arbitration documentée du maintainer.

Les méthodes de reproduction sont les commandes de contrôle existantes, la méthode de téléchargement/vérification officielle et la méthode de rejeu du parser. Les vérifications sont la provenance des sources et le rejeu du parser, sans réexécuter les tests de tâches.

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
