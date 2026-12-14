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
officiel n’est introduite pour contourner ce constat. Ce rapport no-go officiel
reste la référence publiée, conservée telle quelle. Un profil de grading
**dérivé localement** a été arbitré par le mainteneur le 10 décembre 2026 et cette
décision est consignée dans [l'ADR-0007](../../adr/0007-derived-grading-profile-for-one-instance.md) :
il corrige les deux listes scorées de cette
seule tâche et fait passer les deux contrôles no-agent, sans changer le code, le
`test_patch`, les images ni le grader officiel (voir
[la section dédiée](#dérivation-locale-du-grading-autorisée-le-10-décembre-2026)).
Ce profil est publié séparément et ses résultats ne sont pas comparables à
l'officiel ; **la qualification d'exécution de TE reste refusée.**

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
| Rejeu du parseur officiel SWE-bench 3.0.0 sur les logs archivés | Détecte ERROR sur le contrôle négatif et PASSED sur le gold pour `test_makemigrations_consistency_checks_respect_routers` | Ce test n'est dans aucune des deux listes notées ; `FAIL_TO_PASS` (`test_squashmigrations_initial_attribute`) passe sur les deux ; Rejeu des logs archivés uniquement ; aucun nouveau test de tâche ni score ; conserve le score officiel inchangé |
| Vérification de l'image Docker | Commits distincts, arbre suivi identique et état propre | `git_head`: 08b78208, `git_base`: f8fab6f9, `git_head_tree`=`git_base_tree`: 65f8c6d08412ffcba7e2422f2ed5b5d08a10a7ba, git status --porcelain: empty |
| Contrôles des artefacts de grading | 7/7 artefacts archivés correspondent à `grading-control.json` publié ; 10 tests de qualification passent | Aucune modification de code de comportement nécessaire |

**Conclusion** : incohérence externe des métadonnées officielles confirmée pour ces lignes épinglées ; aucune preuve de correction locale n'est établie. Le score officiel et le manifeste figé restent inchangés.

**Décision requise** : il faut qualifier la provenance/cohérence des métadonnées de grading **avant** toute modification de métadonnées ou de protocole. Tout changement de snapshot ou de protocole exige un nouveau manifeste avec **arbitrage documenté du mainteneur**.

Les [commandes de reproduction](#annexe--reproduction-minimale) vérifient la provenance des sources et rejouent le parseur, sans réexécuter les tests de tâches.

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

## Annexe : reproduction minimale

Depuis la racine du dépôt, ces commandes vérifient les sources et rejouent les
logs archivés. Elles ne relancent aucun test de tâche. Les images doivent déjà
être disponibles. Le téléchargement des sources nécessite le réseau ; les deux
autres contrôles sont hors réseau. Aucun conteneur agent n'est lancé.

### Sources officielles épinglées

```sh
rtk docker run --rm -i \
  sha256:95ea1db978b16d4c47559997e976d7f5a1d7452d76254bf35b9e48a8cd41b6b4 \
  python - <<'PY'
import hashlib, io, json, requests
import pyarrow.parquet as pq
sources = [
    ('SWE-bench_Verified', 'c104f840cc67f8b6eec6f759ebc8b2693d585d4a',
     'a45b1fe4e2f0c8390b2b2938ac83e92ed5979000856808f3679c07812e9e6dcd',
     'e1b70254514c107a92a37514ee94faae646baed60f97bd535097bb910d042df5'),
    ('SWE-bench', 'e48e2bd1e9fecd5bbd641e9414ac59da9f2e69f6',
     'db4f70ef735b3162c74801ddcdf8d7bae8d704193788c6d844f898c20b571cbb',
     'aee12e480114895142b1697d94d3aec0feeb3510516965231c79f8bf57ca01ff'),
]
for dataset, rev, expected_raw, expected_rows in sources:
    url = f'https://huggingface.co/datasets/princeton-nlp/{dataset}/resolve/{rev}/data/test-00000-of-00001.parquet'
    response = requests.get(url, timeout=90)
    response.raise_for_status()
    raw = response.content
    rows = pq.read_table(io.BytesIO(raw)).to_pylist()
    canonical = json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    assert hashlib.sha256(raw).hexdigest() == expected_raw
    assert hashlib.sha256(canonical).hexdigest() == expected_rows
    row = next(r for r in rows if r['instance_id'] == 'django__django-7530')
    print(json.dumps({'dataset': dataset, 'parquet_sha256': expected_raw,
        'canonical_rows_sha256': expected_rows, 'FAIL_TO_PASS': row['FAIL_TO_PASS'],
        'test_patch_sha256': hashlib.sha256(row['test_patch'].encode()).hexdigest()}))
PY
```

Seuls des identifiants de tests et des empreintes sont affichés, jamais les patches.
La révision courante peut être consultée via les API publiques
[Verified](https://huggingface.co/api/datasets/princeton-nlp/SWE-bench_Verified) et
[SWE-bench complet](https://huggingface.co/api/datasets/princeton-nlp/SWE-bench).
Le 10 décembre 2026, leurs champs `sha` étaient identiques aux révisions ci-dessus.

### Rejeu du parseur officiel

Les deux logs archivés doivent être disponibles aux chemins indiqués. Seuls ces
logs sont montés en lecture seule, sans les patches ni les solutions.

```sh
rtk docker run --rm --network none -i \
  --mount "type=bind,source=$PWD/experiments/.native-runs/te136-grading-controls/no-fix.log,target=/logs/no-fix.log,readonly" \
  --mount "type=bind,source=$PWD/experiments/.native-runs/te136-grading-controls/gold.log,target=/logs/gold.log,readonly" \
  sha256:95ea1db978b16d4c47559997e976d7f5a1d7452d76254bf35b9e48a8cd41b6b4 \
  python - <<'PY'
import hashlib, json
from pathlib import Path
from swebench.harness.log_parsers.python import parse_log_django
for name in ('no-fix', 'gold'):
    raw = Path(f'/logs/{name}.log').read_bytes()
    statuses = parse_log_django(raw.decode(), None)
    selected = {k: v for k, v in statuses.items() if
        'test_makemigrations_consistency_checks_respect_routers' in k or
        'test_squashmigrations_initial_attribute' in k}
    print(json.dumps({'control': name, 'log_sha256': hashlib.sha256(raw).hexdigest(),
                      'statuses': selected}))
PY
```

### Identité de l'arbre de code

```sh
rtk docker run --rm --network none --platform linux/amd64 --entrypoint bash \
  sha256:843450ff83f444aa4626d05cffc0c912b79eb26045f2f625a4f2dd2b58d627f4 \
  -lc 'cd /testbed && git rev-parse HEAD HEAD^{tree} f8fab6f90233c7114d642dfe01a4e6d4cb14ee7d^{tree} && git status --porcelain'
```

Les deux objets tree Git (SHA-1) doivent être
`65f8c6d08412ffcba7e2422f2ed5b5d08a10a7ba` et l'état doit être propre.
Les commandes à l'intérieur de ces images utilisent les outils qui y sont installés.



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
  Code Memory, saturation représentative, rentabilité ou performance modèle n’est mesurée.
- Tous les coûts fournisseur sont absents : les compteurs du provider scripté ne
  permettent pas de fixer un budget Vibe. Les lanes payantes et multi-conversations
  restent à qualifier séparément.

La [spec mère #151](https://github.com/maurice30120/TokenEconomizer/issues/151)
fixe l'ordre de la suite : terminer la qualification (grading, quatre bras,
persistance/reprise et plusieurs cycles natifs suivis de tâches), puis faire
valider le plan, les critères d'analyse et le budget de la référence réelle.
Cette référence conserve digest et prompt inchangés et commence par un dépôt
pilote complet, quatre bras et seed 0. Les rejeux hors ligne, l'arbitrage des
variantes et les expériences viennent ensuite ; #130 ne bloque pas cette
référence inchangée. #136 reste ouverte ; aucune campagne n'est autorisée ici.

## Dérivation locale du grading (arbitrée le 10 décembre 2026)

Le mainteneur a explicitement autorisé la dérivation locale des seules listes scorées
de `django__django-7530` (réfs #136/#151), et l'arbitrage que #151 exige est consigné
dans [`docs/adr/0007`](../../adr/0007-derived-grading-profile-for-one-instance.md) :
ce qui est décidé, ce qui ne change pas, les limites de comparabilité et la
reproduction y sont écrites une fois, et cette page ne les redit pas. En résumé :
`FAIL_TO_PASS` reçoit le test que le `test_patch` épinglé fait échouer, et
l'ancien test, qui passe déjà, rejoint `PASS_TO_PASS`. Le manifeste officiel,
les snapshots épinglés, le code du grader et le no-go publié restent inchangés.

La reclassification est exacte et se limite à cette ligne :
`test_makemigrations_consistency_checks_respect_routers`, que le `test_patch`
épinglé fait échouer (**régression** réelle), entre dans `FAIL_TO_PASS` ;
`test_squashmigrations_initial_attribute`, qui passait déjà sans correction,
rejoint `PASS_TO_PASS`. La sélection reste les 277 tâches TE dans le même ordre,
avec les mêmes seeds 0/1/2 et les mêmes quatre bras ; le code, le `test_patch`,
les images et le code de scoring SWE-bench 3.0.0 officiel ne changent pas.

Deux artefacts séparés :

- [`manifest-derived-v1.json`](manifest-derived-v1.json) : manifeste public
  produit par le CLI de dérivation (empreintes, identifiants de tests,
  provenance) ;
- [`grading-control-derived-v1.json`](grading-control-derived-v1.json) :
  contrôles no-agent frais en Docker sur ce profil dérivé, avec les SHA-256 des
  artefacts, sans aucune solution.

| Mesure | Résultat |
| --- | --- |
| Suite pytest réelle du dépôt sous Docker | 50 tests réussis ; aucun test de tâche |
| Contrôle négatif dérivé, conteneur frais sans fix | 63 tests exécutés, 1 ERROR, `resolved=false` |
| Contrôle positif dérivé, patch de référence | 63 tests exécutés, `OK`, `resolved=true` |
| Sortie du checker | code 0 |
| `eval.sh` produit vs original | octet pour octet identique |

Aucun appel modèle payant, aucun provider factice, aucun modèle n'intervient.
Aucune qualification de bras natifs ni de cycles n'est inférée de ces
contrôles, et ces résultats locaux ne sont pas comparables à l'officiel : aucun
score « corrigé-officiel » n'est revendiqué.

### Reproduire la dérivation

La table de grading est **privée** (clés de réponse) et ne va jamais dans git ;
seul le manifeste public est publiable. Le CLI refuse d'écraser une sortie
existante : utiliser un répertoire **neuf et vide** sous `experiments/.native-runs/`,
par exemple `te136-derived-repro` (choisir un autre nom s'il existe déjà), jamais
les répertoires déjà archivés ni le manifeste suivi. Les deux exports épinglés
sont montés en lecture seule à `/inputs`, la sortie privée à `/private-output`.

```sh
rtk mkdir -p experiments/.native-runs/te136-derived-repro

rtk docker run --rm \
  --mount "type=bind,source=$PWD,target=/workspace" \
  --mount "type=bind,source=$PWD/experiments/.native-runs/te136-inputs,target=/inputs,readonly" \
  --mount "type=bind,source=$PWD/experiments/.native-runs/te136-derived-repro,target=/private-output" \
  sha256:95ea1db978b16d4c47559997e976d7f5a1d7452d76254bf35b9e48a8cd41b6b4 \
  python experiments/scripts/derive_te_grading.py \
  --verified /inputs/te-cl-verified.json \
  --full /inputs/te-historical-full.json \
  --out-grading /private-output/grading.json \
  --out-manifest /private-output/manifest.json
```

Le manifeste public généré peut être comparé au manifeste suivi ; le grading
reste privé. L'hôte ne fait qu'orchestrer Docker, sans provider ni modèle :

```sh
rtk python3 experiments/scripts/check_te_grading_control.py \
  --grading experiments/.native-runs/te136-derived-repro/grading.json \
  --grading-manifest experiments/.native-runs/te136-derived-repro/manifest.json \
  --instance django__django-7530 \
  --out experiments/.native-runs/te136-derived-repro/controls \
  --grader-image sha256:95ea1db978b16d4c47559997e976d7f5a1d7452d76254bf35b9e48a8cd41b6b4
```

Le contrôle lie les deux fichiers avant tout conteneur : identité du profil,
digest des lignes de grading, empreinte de sélection et hash des champs de
grading de la tâche demandée. Le profil corrige une seule ligne mais couvre les
277 tâches, donc les contrôles des autres tâches incluses restent liables.
Sans `--grading-manifest`, la même commande rejoue les contrôles officiels
d'origine avec la table de grading publiée ; les deux preuves restent séparées.
Aucun score issu de ces artefacts n'est comparable à l'officiel, et la
[spec mère #151](https://github.com/maurice30120/TokenEconomizer/issues/151)
reste l'autorité : l'ordre de la suite et la qualification d'exécution ne sont
pas modifiés par cette dérivation.

## Calibration

Mesures du **10 décembre 2026**, hors Docker, hors réseau, sans appel modèle payant.
Elles **ne qualifient pas le workload** et ne remplacent aucun des documents de cette
page : le grading **officiel** reste refusé — c'est le profil dérivé, décrit plus haut, qui
passe ses contrôles — `django__django-7530` reste l'instance bloquante du grading officiel,
et l'audit ne modifie aucune liste, aucun ordre ni aucun JSON.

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
print(report["exports"]["status"], [e["sha256"] for e in report["exports"]["attested"]])
PY
```

### Attestation des deux exports (11 décembre 2026)

**11 décembre 2026, hors Docker, hors réseau, sans appel modèle payant.** Cette section
s'ajoute à la calibration ci-dessus sans en modifier une seule affirmation : les comptes restent
**251 / 16 / 10** sur les 277 tâches, le grading **officiel** reste refusé, le profil
**dérivé** reste le seul à passer ses contrôles et le workload reste figé sans être
qualifié.

Jusqu'ici `load_exports()` de
[`experiments/te_harness/grading_audit.py`](../../../experiments/te_harness/grading_audit.py)
se fiait au **nom** des deux fichiers : un export absent était ignoré en silence, et un
export substitué ou tronqué, déposé sous le bon nom, devenait la vérité de calibration.
Chaque export est désormais **attesté par son empreinte canonique des lignes** avant qu'une
seule de ses lignes ne serve.

| Export | Source épinglée | Lignes | Empreinte canonique (sha256) |
| --- | --- | --- | --- |
| `te-cl-verified.json` | `princeton-nlp/SWE-bench_Verified@c104f840` | 500 | `e1b70254514c107a92a37514ee94faae646baed60f97bd535097bb910d042df5` |
| `te-historical-full.json` | `princeton-nlp/SWE-bench@e48e2bd1` | 2 294 | `aee12e480114895142b1697d94d3aec0feeb3510516965231c79f8bf57ca01ff` |

- **Une seule source de vérité.** Les deux empreintes et les révisions de dataset dont elles
  viennent vivent dans
  [`experiments/te_harness/pinned_exports.py`](../../../experiments/te_harness/pinned_exports.py),
  importé par `inventory_swebench_cl.py`, `qualify_te_workload.py` et
  `derive_te_grading.py`. La dépendance ne va que dans un sens : `te_harness` n'importe
  jamais depuis `scripts/`, et une régression vérifie qu'aucun script ne recopie les
  empreintes.
- **L'empreinte est celle des lignes, pas celle des octets.** Elle porte sur les lignes
  décodées puis re-sérialisées canoniquement (`sort_keys`, séparateurs `,` et `:`, UTF-8) :
  elle atteste la **donnée**. Un jeu de lignes modifié, tronqué ou substitué est refusé ;
  une copie réindentée des mêmes lignes n'est pas une substitution et reste lisible.
- **Une substitution est refusée bruyamment.** `pinned-export-refused` nomme le fichier,
  l'empreinte attendue avec sa source et sa révision, et l'empreinte observée ; aucune ligne
  de ce fichier n'est utilisée, et l'audit ne rend aucun verdict. Mesure sur une copie réelle
  de `te-cl-verified.json` à laquelle il manque sa dernière ligne : 499 lignes sur 500,
  refusée, avec `e1b7025…` attendu et `a0c8ca0…` observé.
- **Un fichier illisible ou tronqué est refusé, jamais ignoré.** Il est présent : ce n'est
  pas une absence, et un téléchargement interrompu ne doit pas se déguiser en skip.
- **L'absence reste une preuve insuffisante explicite.** Aucun export n'est requis pour que
  la suite hors ligne tourne : leur absence donne `insufficient_evidence` par tâche, et
  `report["exports"]["status"]` vaut `absent` (ou `partial` si un seul des deux est
  présent), jamais un workload cohérent.
- **Le rapport dit ce qu'il a lu.** `report["exports"]` porte, pour chaque export attesté,
  son nom, sa source, sa révision, son empreinte et son nombre de lignes. Les exports et
  leurs logs bruts restent hors git : cette page ne publie que des empreintes.
- **`TE_NATIVE_RUN_ROOT`** pointe un autre `.native-runs` : un worktree, qui ne peut pas
  contenir ces archives ignorées, lit celui du checkout qui les détient plutôt que de sauter
  la preuve.

Régressions : `test_a_substituted_export_is_refused_with_file_expected_and_actual` et
`test_a_truncated_export_is_refused_rather_than_skipped_as_absent` dans
[`experiments/tests/test_grading_audit.py`](../../../experiments/tests/test_grading_audit.py),
ainsi que `test_the_two_archived_exports_are_attested_against_the_published_pins` : cette
dernière saute, bruyamment et en nommant le fichier manquant, dans un arbre sans les
archives — et un saut n'est pas une validation de ces archives.

## Verdict nommé du contrôle

**10 décembre 2026, hors Docker, hors réseau, sans appel modèle payant.** Cette section
s'ajoute au reste de la page sans en modifier une affirmation : le grading **officiel**
reste refusé, le profil **dérivé** passe ses contrôles, et le workload reste figé sans être
qualifié.

Le contrôle négatif/positif ne répond plus par le seul booléen `controls_passed`, qui ne
disait ni **quel profil** il jugeait, ni pourquoi il refusait. Il rend un verdict nommé et
ses raisons, décidés hors Docker par
[`experiments/te_harness/grading_control.py`](../../../experiments/te_harness/grading_control.py)
(bibliothèque standard seule, aucun `swebench` importé) :

| Verdict | Ce qu'il établit |
| --- | --- |
| `controlled` | l'arbre non modifié n'est pas résolu, le patch de référence l'est, et aucun invariant de `grading_audit` n'est violé, sur le profil réellement lié |
| `metadata_inconsistent` | les listes scorées en vigueur ne peuvent pas exprimer le test discriminant de l'instance (`grading_audit` est délégué, jamais réimplémenté) |
| `positive_control_failed` | le patch de référence n'atteint pas `resolved=true` sur des métadonnées cohérentes |
| `harness_failed` | le run n'a produit aucune carte de statuts exploitable (log muet, ou patch non appliqué) |

La priorité, explicite et testée, va du plus pauvre en preuve au plus riche :
`harness_failed`, puis `metadata_inconsistent` (une liste qui ne peut pas exprimer
l'instance est terminale, et un `gold` manqué l'est *à cause d'elle*), puis
`positive_control_failed`, puis `controlled`. Une donnée absente n'est jamais un succès, et
un invariant que l'audit ne peut pas évaluer refuse en le nommant plutôt que de le compter
comme satisfait.

Le verdict porte sur la ligne que les conteneurs ont **réellement reçue**, et il dit
laquelle : `control.audit` porte le verdict de `grading_audit` sur cette ligne, et
`grading_manifest_bound`, `grading_profile_id`, `selection_sha256`,
`parent_selection_sha256` et `grading_rows_sha256` nomment le profil. C'est le lien entre
les deux modules : `grading_audit` **nomme** la violation
(`unscored_test_patch_test`, `fail_to_pass_passes_at_base`), `derive_te_grading` la
**corrige** dans un profil dérivé, et le contrôle dit lequel des deux il a jugé.
`control.json` gagne `verdict`, `reasons` (code, moitié, détail) et `halves`, conserve
`controls_passed` avec exactement son ancien sens, et conserve toute clé déjà présente dans
le fichier de destination — les deux contrôles publiés sont annotés à la main après le run.
Le code de sortie ne change pas : **0** pour `controlled`, **1** sinon.

### Les deux verdicts, sur les preuves déjà publiées

Rendus hors Docker sur les `reports` des deux documents de cette page, sans nouvelle
exécution conteneur :

| Profil jugé | Verdict | Raisons |
| --- | --- | --- |
| officiel — [`grading-control.json`](grading-control.json) | `metadata_inconsistent` | `unscored_test_patch_test` (le test que le `test_patch` modifie n'est dans aucune liste), `fail_to_pass_passes_at_base` (le seul `FAIL_TO_PASS` passe sans correctif), `negative_control_resolved` |
| dérivé — [`grading-control-derived-v1.json`](grading-control-derived-v1.json) | `controlled` | aucune |

Le premier verdict est l'anomalie officielle, expliquée. Le second dit que **sur le profil
dérivé** — et seulement sur lui — l'arbre non modifié ne résout plus et le patch de
référence résout : c'est la correction autorisée, pas la qualification du workload. Aucune
liste officielle n'est modifiée, aucun ordre, aucun seed, aucun bras.

### Ce que cette section ne prouve pas

- Aucune exécution conteneur n'est ajoutée ici : les deux verdicts sont rendus sur les
  rapports déjà publiés, et la clé `verdict` n'est donc pas encore écrite dans un
  `control.json` publié. Un re-run l'ajoutera, en conservant toutes les clés présentes.
- `controlled` sur le profil dérivé ne qualifie ni les quatre bras natifs sur TE, ni la
  persistance, ni la reprise, ni plusieurs cycles, ni la campagne Vibe #133. Le grading
  **officiel** reste refusé et `django__django-7530` en reste l'instance bloquante.

## Consolidation de la qualification — 14 décembre 2026

Les trois cases non cochées de la spec demandaient, ensemble, un document qui dise **pour
chaque critère** ce qu'un artefact règle déjà et **quelle figure n'a aucun producteur**. Ce
document existe maintenant : [`consolidation.json`](consolidation.json), généré, sans
horodatage, reproductible à l'octet, et **aucune figure n'y est écrite à la main**.

```sh
cd experiments && python -m te_harness.corpus_qualification \
  --out ../docs/benchmark/te-workload-136/consolidation.json
```

Il ne relance rien : il lit les documents déjà publiés (le manifeste gelé, `qualification.json`,
`native-probe.json`, les deux `grading-control`, `provenance.json`, le couple
`qualification-159/` et le manifeste du rejeu `calculator`), et les nomme tous dans `sources`.
`experiments/tests/test_corpus_qualification.py` régénère le fichier depuis ces entrées et
compare les octets. Deux formes seulement, la même vocabulaire que le rapport #159 :
`measured(value, basis)` pour une figure dérivée d'un document nommé, `not_measured(reason,
producer)` pour un trou et l'instrument qui le remplirait ; une **affirmation** est une
troisième forme, `{"settled": true, "claim": …, "artifact": …}`, parce que « c'est prouvé, voici
où » et « ce nombre vient de là » ne sont pas la même assertion.

### Les trois critères restants, un par un

| Critère | Verdict | Réglé par | Producteur manquant |
| --- | --- | --- | --- |
| **(i)** couple agent/runner sous Docker : versions, images par digest, grader officiel, quatre bras, persistance/reprise, cycles | **non atteint** | ordre gelé et son empreinte ; dix images Django locales ; CLI dans l'image, 40 conversations, 4 bras ; persistance/reprise/réinitialisation ; 2 cycles | `swebench==3.0.0` (paquet, `TE_SWEBENCH_REPO` ou image du grader) pour le **grading** ; `docker image inspect` par tâche pour les 276 digests restants |
| **(ii)** configuration effective, traces natives, admissions/livraisons, saturation, comptabilité complète | **non atteint** | configuration effective, traces nommées par tâche, 40 conversations, 23 trous nommés par #159 | un run payant avec son modèle facturé (résolution) et son coût fournisseur ; `diagnose_knowledge_stock.py` sur un cycle qui a réellement appelé un modèle ; un module scripté qui fonde une livraison |
| **(iii)** apparier les cellules historiques | **non atteint** | les 229/49/1, les rangs historiques conservés, la clé d'appariement champ par champ | un manifeste de cellules publiées ; `swebench==3.0.0` par cellule ; des lignes payées avec modèle et coût |

Aucun des trois n'est coché par cette page : elle publie ce qui est réglé et ce qui manque,
avec son producteur, et c'est exactement ce que les trois cases demandent tant que le grader
est absent.

### L'ordre gelé, son empreinte et son attestation

| Mesure | Valeur | Artefact |
| --- | ---: | --- |
| Tâches de la sélection figée | **277** | `manifest.json` `sequences` |
| Empreinte recomposée (`canonical_sha256` sur les clés gelées) | **égale** au `selection_sha256` publié | `frozen_order.fingerprint` |
| Tâches de provenance (les résultats publiés) | **229** | `te_bench/workloads.py` `SWEBENCH_INSTANCES` |
| Extensions ajoutées (sklearn 29, sympy 20) | **49** | `workloads/swebench.json` `added` |
| Exclusions (`scikit-learn__scikit-learn-14710`) | **1** | `workloads/swebench.json` `excluded` |
| Tâches appariables par identité et rang | **228** | `pairing.counts.pairable` |
| Dépôts qui conservent le rang historique de chaque tâche appariable | **6 / 6** | `pairing.repositories[].rank_preserved` |

Le manifeste n'est pas cru : son empreinte est **recalculée** avec le digest canonique du gel,
et un manifeste modifié perd son attestation (`test_a_manifest_that_was_tampered_with_loses_its_fingerprint`).
C'est le seul ajout de cette page à ce que #159 avait déjà mesuré.

### Versions effectives et images

| Version | Valeur | Où |
| --- | --- | --- |
| CLI de la lane (dans l'image officielle) | `vibe 3.2.1`, Python `3.12.12` | `native-probe.json` `cli_version`, `lane_stamp` |
| Grader candidat | `swebench==3.0.0`, **non qualifié pour ce workload** | `manifest.json` `versions` |
| Image du grader | `sha256:95ea1db9…41b6b4` | `qualification.json` `docker.grader_image_id` |
| Docker | `29.5.2` (calibration), `29.10.1` (fenêtre) | `qualification.json`, `qualification-run.json` `preflight` |
| Hôte / plateforme des tâches | `arm64`, images amd64 officielles **sous émulation** | `qualification.json` `docker` |
| Image officielle attestée par digest | `django-7530` → `sha256:843450ff…627f4` | `provenance.json` `docker_verification` |
| Image dérivée de la lane | `…django-7530:9893e4c241d4` → `sha256:5ba38ac6…6a35d` | `native-probe.json` `images` |
| Digests absents du manifeste gelé | **277 / 277** (`image_digest: null`) | `images.manifest_image_digest_absent` |

La moitié « versions » du critère (i) est donc réglée pour ce que la lane a réellement chargé ;
la moitié « images par digest » ne l'est que pour **une** tâche. Les 276 autres images n'ont pas
de digest attesté, et les tirer est précisément ce que cet hôte ne peut pas faire.

### Ce que cet hôte sait faire ce jour — relevé de la session, pas une nouvelle exécution

Commandes exécutées dans ce worktree le 14 décembre 2026, sortie recopiée :

```console
$ .venv/bin/python -c 'import swebench'
ModuleNotFoundError: No module named 'swebench'
$ echo "[$TE_SWEBENCH_REPO]"
[]
$ docker image inspect te136-grader:3.0.0
Error response from daemon: No such image: te136-grader:3.0.0
$ docker version --format '{{.Server.Version}}'
29.10.1
$ docker image inspect swebench/sweb.eval.x86_64.django_1776_django-7530:latest --format '{{.Id}}'
sha256:843450ff83f444aa4626d05cffc0c912b79eb26045f2f625a4f2dd2b58d627f4
$ docker images | grep -c sweb.eval.x86_64.django
10
$ vibe --version
vibe 3.2.3
```

Trois conséquences, toutes mesurées et aucune nouvelle : le paquet du grader est **absent**, son
image **aussi** (elle existait le 11 décembre), et `TE_SWEBENCH_REPO` n'est pas défini — aucun des
trois chemins du grading officiel n'est ouvert. Le tirage de nouvelles images reste bloqué, donc
les dix images Django locales sont tout ce qui est attestable ici. Le `vibe 3.2.3` du `PATH` de
l'hôte n'est pas contradictoire avec le `3.2.1` enregistré : la lane monte son propre arbre Linux
épinglé, et c'est lui que `native-probe.json` atteste.

Le seul fait **nouveau** de ce relevé : l'identifiant de l'image locale de `django-7530` est
*exactement* le `sha256` que `provenance.json` publie. Le digest enregistré et l'image présente
sont donc la même, et cette égalité se revérifie en une commande.

### Quatre bras, persistance/reprise, cycles réellement observés

| Geste | Mesure | Artefact |
| --- | ---: | --- |
| Bras déclarés / exécutés sur la fenêtre | **4 / 4** | `manifest.json`, `qualification-run.json` |
| Tâches par cellule | **10** | `cells[].tasks` |
| Conversations tenues | **40**, une par tâche, `second_attempts: []` | `cells[].conversations` |
| Cellules exécutées (verdict du runner) | **0** | `totals.cells_executed` |
| Cycles du proposeur demandés | **2** (5 + 5) | `qualification-run.json` `cycles` |
| Tâches en cycle ultérieur / cartes livrées | **5 / 0** | `cells[].delivery` |
| Ticks par bras | **non mesuré** | le document de run ne les porte pas ; ils sont dans les 40 `row.json` du run, hors git |

Persistance, isolation, réinitialisation du code et reprise restent celles que #159 publie
(section 5) : une `vibe-home` par tâche, un conteneur neuf par tâche à son `base_commit`, aucun
patch qui survit, et une seconde invocation qui ne redemande **rien** au démon. Le document de
cette reprise, `qualification-resume.json`, est une sortie de run : la page #159 le dit, et
`persistence.resume.artifact` le redit ici plutôt que de le citer comme s'il était dans l'arbre.

### La clé d'appariement : quels champs apparient, lesquels ne peuvent pas, et pourquoi

`pairing.required_fields` porte dix-sept champs. Douze sont attestables aujourd'hui par les
documents de ce dépôt — identité, dépôt, rang, `base_commit`, `environment_setup_commit`,
version du grader, agent, version de la CLI, seed, tentatives, état, cadence. Cinq ne le sont
pas, et chacun porte l'instrument qui lui manque :

| Champ | Pourquoi il faut qu'il apparient | Ce qui manque |
| --- | --- | --- |
| `plugin` | les bras comparatifs portent le plugin, la lane historique est sans plugin | un run de la voie comparative qui enregistre la version du plugin chargé |
| `model` | l'identité du modèle facturé est la capacité de l'agent ; un provider scripté n'est pas un modèle | un run payant dont la ligne porte le modèle résolu |
| `grading_profile` | une ligne officielle et une ligne ADR-0007 ne sont pas comparables | `swebench==3.0.0` par ligne, avec l'empreinte des listes |
| `usage` | les jetons sont le dénominateur de tout coût | les `row.json`/`export.json` du run, hors git |
| `cost` | un coût n'apparie qu'à fournisseur, modèle et prix identiques au même instant | un coût facturé, avec son modèle et sa date |

Quatre cellules historiques sont nommées, et **aucune n'apparie** aujourd'hui : la fenêtre #159
(40 conversations, 0 tâche gradée), le run payant #166 (gradé par le profil **dérivé**, donc
comparable à lui-même seulement), les 229 tâches de provenance (aucun manifeste de cellules
publiées ne dit quelle liste, quel ordre, quelles tentatives et quelle comptabilité les
résultats publiés ont réellement exécutés), et le rejeu `calculator` (deux runs, 84 lignes, ni
identité TE ni ordre TE, et son propre manifeste le dit non représentatif).

Le déplacement de rang est exact et vaut d'être noté : `scikit-learn__scikit-learn-14710` est
exclu de la sélection courante mais occupait le **rang 22** de la liste de provenance, donc une
cellule qui a exécuté la liste complète numérote **dix** tâches sklearn un cran plus bas que
l'ordre TE. Les rangs restent comparables partout ailleurs, ce que
`pairing.repositories[].rank_preserved` mesure.

### Le profil dérivé reste un diagnostic séparé

`grading.derived_profile` porte `official_comparable_score: false`, `is_official_data: false` et
`is_corrected_official_data: false`, avec l'ADR-0007, `manifest-derived-v1.json`, l'empreinte de
la sélection dérivée (`5253383784…`) et les **deux** listes reclassées. Ce document ne le
présente jamais comme un score : un run gradé par lui est comparable à un autre run gradé par
lui, et à aucune figure SWE-bench publiée. Les contrôles publiés le disent dans le même sens :
`grading-control.json` → `controls_passed: false` (l'anomalie officielle), l'équivalent dérivé
→ `true`.

### La campagne #133 reste bloquée

`campaign.blocked: true`, `campaign_qualified: false`, `technical_qualified: false`, et les
**six** motifs de campagne plus les **trois** motifs techniques de #159 y sont recopiés depuis
leurs documents, ainsi que les **cinq** conditions du gel (`manifest.json` `gates`) et
**zéro** appel modèle payant. Rien de cette page n'autorise une cellule payante.

### Ce que cette page ne prouve pas

- Elle ne coche **aucun** des trois critères. Le grading officiel reste sans producteur ici, et
  un `resolved` absent n'est pas un zéro.
- Elle n'ajoute **aucune** exécution conteneur : elle relit des documents, recalcule trois
  choses (l'empreinte du gel, le partage 229/49/1, les rangs) et republie le reste avec sa
  source.
- Elle ne mesure ni saturation, ni admission, ni livraison : les **13** trous de
  `not_measured` nomment chacun son producteur, et les 23 trous du rapport #159 restent ouverts.
- Elle ne touche ni la sélection figée, ni les métadonnées, ni les listes du grader : toute
  modification de ces objets exige un arbitrage, et `untouched` le rappelle dans le document.
- Elle ne remplace pas #159 : elle en dépend, et cite ses sections plutôt que de les rejouer.
