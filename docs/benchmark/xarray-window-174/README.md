# Préflight gratuit de la série xarray courte (#197, spec #174)

Statut **de ce préflight, à sa date et sur cet hôte** : **fenêtre figée, deux portes interrogées,
dix images absentes de cet hôte, 0 tâche exécutée, 0 appel modèle payant.** La série payante a
depuis été exécutée : son rapport est [`run-199.md`](run-199.md) (#199). Cette page reste le
**dossier du préflight** — elle n'est pas réécrite après coup : les mesures du §1 sont celles de son
hôte et de son horodatage, et le §7 dit ce qui bloquait alors, pas ce qui bloque aujourd'hui.

Cette page est celle depuis laquelle un mainteneur approuve — ou refuse — le plan de
`launch-plan.md`. Elle publie ce que le préflight a réellement mesuré, ce qu'il a refusé de
supposer, et ce qui reste à faire avant la première dépense. Aucun chiffre n'y est une estimation
présentée comme une mesure : quand une valeur n'a pas de producteur sur cet hôte, c'est écrit.

Documents machine :

- [`selection.json`](selection.json) — la fenêtre figée : positions 12 à 21 de `pydata/xarray`
  dans l'ordre du manifeste, avec `base_commit`, image officielle, et les digests d'énoncé et de
  grading de chaque tâche. Généré, sans horodatage, régénérable à l'octet près.
- [`preflight.json`](preflight.json) — le dossier de préflight : la fenêtre, l'état par tâche, le
  document du runner, les deux portes, le profil de grading, les racines, et le plan à approuver.
  **Relevé daté d'un seul hôte**, pas une cible de régénération : §9 dit ce que cela change.

Les deux sont produits par une seule commande (§8) et épinglés par
`experiments/tests/test_xarray_window_preflight.py` — celui-ci dit, pour chacun, ce qu'il épingle
(§9).

## 1. Ce qui a été mesuré dans cette session

| Geste | Résultat mesuré | Base |
| --- | --- | --- |
| Fenêtre dérivée du manifeste gelé | **10 tâches**, positions **12 à 21**, dans l'ordre | `manifest.json` `sequences[5].tasks` filtré sur `position` |
| Accord manifeste ↔ workload | mêmes 10 identifiants, même ordre | `experiments/workloads/swebench.json` `groups['pydata/xarray'][11:21]` |
| Préflight des images, `docker image inspect` (ne télécharge jamais) | **0 présente, 10 absentes**, démon Docker **29.5.2** | `preflight.json` → `runner_document.preflight` |
| Cellules planifiées (2 bras × 1 dépôt × 1 seed) | **2** | `runner_document.totals.cells` |
| Cellules exécutées | **0** | `runner_document.totals.cells_executed` |
| Tâches marquées `executed` | **0** (les 10 sont `pending`, motif `insufficient_evidence`) | `preflight.json` → `series` |
| Porte de lane (`te_bench.qualification`) | `unqualified-lane`, `qualified: false`, `campaign: false`, mode développement autorisé | `experiments/qualification.json` |
| Porte de plan (`te_harness.campaign_plan`) | **`incomplete`** — n'autorise aucune campagne, et n'est **pas consultée** en développement | `docs/benchmark/campaign-plan-151/plan.json` |
| Dépense | **0 USD**, **0** appel modèle | `spent` |

## 2. La fenêtre, et le sélecteur qu'il a fallu ajouter

La fenêtre n'est **pas recopiée** : `te_harness.window_preflight.freeze()` la demande à
`four_arm_qualification.Selection.positions`, qui lit le champ `position` du manifeste — le champ
que `experiments/scripts/qualify_te_workload.py` assigne **puis vérifie** (1 à N par dépôt). Les
dix identifiants du §« Décisions d'implémentation » de la spec sont donc la **valeur attendue**
d'un test (`test_the_frozen_window_is_positions_12_to_21_of_the_committed_manifest`), jamais la
source.

Aucun mécanisme existant ne savait nommer cette fenêtre :

- `--tasks N` (`four_arm_qualification`) et `--limit N` (`run_experiment`) sont des **préfixes** ;
- `--task-range A-B` (`run_experiment`) sélectionne des identifiants `task-N`, donc **Web-Bench
  uniquement** — il refuse explicitement un `--task-range` sur SWE-bench.

Le plus petit mécanisme correct est donc un sélecteur de **positions gelées** :
`--positions 12-21` sur le runner (et `Selection.positions` derrière). C'est **lui, et lui seul,** qui
rend la fenêtre gelée exécutable : sans ce sélecteur, les positions 12 à 21 n'ont aucun chemin
d'exécution. #197 l'a choisi pour cela et n'élargit rien d'autre — `--tasks N` reste le préfixe de
#159 (`test_a_window_is_the_repo_s_first_consecutive_tasks_and_nothing_after_them`), `--limit N`
reste le préfixe de `run_experiment`, et ces deux chemins n'ont pas changé. Il refuse un document dont
les positions ne sont pas 1..N, un dépôt absent de la sélection, une fenêtre inversée ou qui sort
de la sélection : une fenêtre silencieusement plus courte évaluerait moins de tâches que
l'opérateur ne le croit, exactement ce que `--task-range` refuse de son côté.
`test_a_position_window_starts_where_the_frozen_positions_say_not_at_the_first_task` et
`test_a_position_window_the_frozen_selection_does_not_hold_is_refused` le tiennent.

**Les énoncés sont les mêmes dans les deux bras** parce qu'il n'y a qu'une fenêtre : le runner
écrit le fichier de tâches de chaque bras depuis la même sélection, et `selection.json` publie le
`problem_statement_sha256` de chacun des dix. Deux bras qui divergeraient sur un énoncé
divergeraient de ce document.

### Ce que ce sélecteur ne change pas, et un désaccord à déclarer

`sweep_plan.group_sizes('swebench')['pydata/xarray']` vaut **39**, et `main_sweep.sh` décide
« cellule finie » en comparant le nombre de lignes stockées à ce nombre. Ce préflight ne touche ni
l'un ni l'autre : il ne passe pas par le planificateur. Conséquence à garder en tête pour
l'exécution : une reprise pilotée par `SKIP_DONE` ou une estimation `sweep_plan` sur xarray
comptera **39** tâches là où la série en fera **10** — l'écart est structurel, il vient du fait
que la fenêtre est minoritaire dans son dépôt, et il est signalé ici plutôt que corrigé dans un
outil que d'autres tickets utilisent. Le lanceur `main_sweep.sh` refuse d'ailleurs
`AGENT=vibe` hors Web-Bench : le seul chemin d'exécution est `python -m
te_harness.four_arm_qualification`, celui du plan.

## 3. Pourquoi c'est un run de développement, par construction

`vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin` est la seule lane pertinente, et
`experiments/qualification.json` la déclare `qualified: false`, `campaign: false`. Interrogée en
mode développement, `te_bench.qualification.decide` répond `unqualified-lane` avec
`development: true` : « un run de développement peut se dérouler, et ce n'est pas une
qualification ». Le dossier enregistre cette réponse telle quelle (`gates.lane`), pas une
reformulation. Le préflight lance donc le runner avec `--development`, exactement comme le plan
de lancement.

Le protocole est `historical-no-plugin` (`te_bench.comparative.PROTOCOL`), seed **0**, bras
`baseline` et `code-memory-only`, une passe (`--cycles 1`).

## 4. Racines distinctes, et aucune tâche marquée exécutée (#184)

Quatre racines, deux paires qui ne se croisent pas :

| Paire | Racines | Qui écrit |
| --- | --- | --- |
| préflight | `/tmp/te174-preflight/state`, `/tmp/te174-preflight/results` | **ce préflight uniquement** |
| exécution | `/tmp/te174-run/state`, `/tmp/te174-run/results` | le ticket d'exécution, plus tard |

`window_preflight._require_distinct` refuse (`roots-not-distinct`) deux racines identiques ou
imbriquées, sur les chemins résolus : `#184` ne garantit pas encore que l'état d'exécution
survive à un préflight, donc les deux ne peuvent pas partager une racine. Le test
`test_the_preflight_marks_no_task_executed_and_leaves_the_execution_roots_alone` vérifie les deux
moitiés de la règle : le préflight écrit sous ses racines, et les racines d'exécution **n'existent
pas** après lui.

**Aucune des dix tâches n'est marquée exécutée** : `preflight.json` publie les dix avec
`state: pending` et le motif `insufficient_evidence` — l'image de la tâche n'est pas présente,
`docker run` la téléchargerait, donc rien n'a été tenté. C'est un fait d'hôte, pas un échec de la
série, et c'est la raison du verdict `insufficient_evidence` du document.

## 5. Le profil de grading, et ses limites

Le profil dérivé d'ADR 0007 (`docs/adr/0007-derived-grading-profile-for-one-instance.md`),
identifié `te277-django7530-grading-v1`, est lié par `TE_SWEBENCH_GRADING`, comme #166 l'a fait.

- **Ce qu'il change** : les listes scorées d'**une** instance. Ce n'est pas pris sur parole : le
  manifeste officiel et le manifeste dérivé sont tous deux commités, et le préflight calcule les
  instances dont le digest de grading diffère. Résultat :
  `changed_instances = ["django__django-7530"]`, `in_window = []`.
- **Ce qu'il ne change pas ici** : le digest de grading des **dix** tâches de la fenêtre est
  identique dans les deux manifestes. Lier le profil ne modifie donc aucune ligne de grading de
  cette série. Le profil est quand même lié, pour que le run ait **une** entrée de grading
  documentée et non deux.
- **Ses limites, conservées telles quelles** : `official_comparable_score` reste faux,
  `is_official_data` et `is_corrected_official_data` restent faux, et `execution_qualified` reste
  faux. Un résultat de cette série est comparable à un autre run gradé par le même profil, et à
  aucun score officiel publié.

## 6. Le plan à approuver

[`launch-plan.md`](launch-plan.md) énonce le modèle, l'estimation, le plafond, la commande exacte
et ce que l'accord ne couvre pas. En résumé : `deepseek-v4-1-flash-1017` (le seul modèle tarifé par
`tokeneconomizer/api_pricing.py`), **20 task-runs** (10 tâches × 2 bras, une conversation chacune,
sans retry), une estimation de **0,47 USD** (ordre de grandeur) et un plafond demandé de
**5 USD**. Le préflight lui-même a dépensé **0**.

L'accord a été donné le **14 décembre 2026** (référence [issue #199](https://github.com/maurice30120/TokenEconomizer/issues/199)),
et le §8 du plan en porte désormais la trace. La série a été exécutée sous ce plafond : son rapport
est [`run-199.md`](run-199.md), et c'est là que se lisent la dépense constatée, les écarts
d'exécution (4 CPU, émulation) et ce que la chaîne Code Memory a — ou n'a pas — produit.

## 7. Ce qui bloque l'exécution sur cet hôte, et ce que cela ne dit pas

Mesuré ici, à la date de cette page :

1. **Les dix images officielles sont absentes.** `docker images | grep -i xarray` ne renvoie rien ;
   le préflight l'a mesuré tâche par tâche. `docker run` les téléchargerait : c'est une décision
   d'exécution, pas de préflight, et leur taille **n'est pas mesurée ici** — je ne l'invente pas.
2. **Ni le grader ni l'export des tâches ne sont disponibles dans cet interpréteur** : `import
   swebench` et `import datasets` échouent tous deux, et `TE_SWEBENCH_REPO` / `TE_SWEBENCH_GRADING`
   ne sont pas définis. Le fichier de tâches (`{instance_id, repo, problem_statement}`) que le
   driver exige ne peut donc pas être produit ici.
3. **Le CLI Vibe installé est `3.2.3`**, hors de `te_harness.vibe.VERIFIED_VERSIONS = ("3.2.0",
   "3.2.1")` : `vibe.require_install()` le refuserait. #166 a tourné sur l'arbre Linux 3.2.1 via
   `VIBE_BIN`, et le plan garde cette variable en prérequis nommé.
4. **Aucune clé n'est définie** dans cet environnement (`MISTRAL_API_KEY` absent) : c'est ce qui
   rend l'absence de dépense vérifiable, et cela ne dit rien de la clé de l'opérateur.

Le verdict `insufficient_evidence` du document signifie **« rien n'a été tenté »**, jamais « la
série a échoué ».

## 8. Reproduire

Le préflight entier (gratuit ; ne télécharge aucune image, n'appelle aucun modèle) :

```bash
cd <ce dépôt>
PYTHONPATH=experiments:. python -m te_harness.window_preflight
```

Il réécrit `selection.json` et `preflight.json`, et son état sous `/tmp/te174-preflight/`.
`--state-root`, `--results-root`, `--execution-state-root` et `--execution-results-root`
déplacent les quatre racines ; `--selection-out` et `--out` déplacent les deux documents.
Le code de sortie est `2` quand le verdict n'est pas `executed`, ce qui est le cas attendu sur un
hôte sans image — `0` signifierait que les dix tâches ont réellement tourné.

Les tests qui épinglent ce paquet :

```bash
python -m pytest tests experiments/tests
```

`test_the_committed_selection_regenerates_byte_identically` re-dérive `selection.json` du manifeste
et compare les octets rendus ; `test_the_estimate_is_regenerable_from_the_committed_corpus`
recalcule l'estimation depuis le corpus commité ; les autres tiennent la fenêtre, les deux portes,
la cadence du proposeur, l'isolation des racines et le profil de grading.

## 9. Pourquoi ce paquet est dans le dépôt

Aucun **résultat de run** n'y figure : pas de `row.json`, pas de transcription, pas de flux, pas de
table dérivée d'un run — le préflight n'a rien exécuté. Les deux documents ne sont pas de même
nature, et la différence est tenue par les tests plutôt que par cette phrase :

- `selection.json` est la **cible de régénération** : dérivé du seul manifeste gelé, sans
  horodatage, il se régénère **à l'octet près** n'importe où —
  `test_the_committed_selection_regenerates_byte_identically` re-dérive les octets et les compare.
- `preflight.json` est un **relevé daté d'un seul hôte** : il enregistre la version du démon Docker
  interrogée (`29.5.2`), la présence de chacune des dix images *sur cet hôte*, et les racines sous
  lesquelles le préflight a écrit. Il ne peut donc pas se régénérer à l'octet près ailleurs. Ce qui
  est épinglé de lui, c'est sa fenêtre, sa structure et ses chiffres
  (`test_the_preflight_record_is_the_window_this_package_froze`,
  `test_the_estimate_is_regenerable_from_the_committed_corpus`,
  `test_the_selection_is_the_regeneration_target_and_the_record_is_one_host`), jamais ses octets sur
  un autre hôte. Le régénérer ici déplace ces faits d'hôte, et c'est attendu : ce document dit ce
  que cet hôte a répondu, pas ce que tout hôte répondrait.

Les deux sont écrits par la commande du §8, et le préflight est gratuit. Supprimer le répertoire
suffit à revenir en arrière — `CLAUDE.md` nomme ce paquet parmi les exceptions à « aucun résultat de
run dans le dépôt » — et rien en dehors n'y lit.

Le rapport de la série payante ([`run-199.md`](run-199.md), #199) n'ajoute **aucun** résultat de run
à ce paquet, et pour la même raison : ses vingt lignes, ses transcriptions et son flux restent hors
du dépôt. C'est de la prose, et son §8 dit où chaque chiffre vit et comment le relire.
