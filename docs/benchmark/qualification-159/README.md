# Qualification technique des quatre bras (#159)

Statut : **machinerie livrée, exécution du corpus refusée — preuve insuffisante, 0 cellule exécutée.**

Cette page publie ce que la machinerie des quatre bras mesure réellement, et ce qu'elle ne peut pas
mesurer ici. Elle suit la règle de `docs/benchmark/digest-variants-130/README.md:394` : un chiffre
sans producteur est publié **non mesuré**, avec son motif, jamais comme un zéro. Depuis le
11 décembre 2026 la règle vaut aussi pour l'absence d'arbre : `measured` n'est vrai que si le
chiffre a été **calculé sur un artefact existant**. Le préflight ci-dessous n'a produit aucune
cellule ; le rapport est donc bâti sur un `--results-root` qui **n'existe pas**, et tout ce qui en
dériverait — lignes, cellules marquées, agrégat — y est un trou nommé, pas un zéro.

Documents machine : [`qualification-run.json`](qualification-run.json) (plan, préflight, grading et
verdict) et [`report.json`](report.json) (rapport, mesuré / non mesuré), tous deux générés, sans
horodatage et reproductibles (§8).

## 1. Ce qui a été exécuté, et ce qui ne l'a pas été

**Exécuté pour de vrai dans cette session :**

| Geste | Résultat mesuré |
| --- | --- |
| Préflight sur les 277 images du manifeste, via `docker image inspect` | **1 présente, 276 absentes** (`django__django-7530` seule), démon Docker 29.5.2 |
| Plan des 72 cellules (6 dépôts × 4 bras × 3 seeds), en **2 cycles** | 72 cellules, **3 324** cellules tâche×bras×seed |
| Cellules exécutées | **0** |
| Cellules par tâche exécutées | **0** |
| Tâches lues pour un verdict de grading | **0** |

**Non exécuté, et le motif réel — pas une impossibilité technique :**

1. **276 des 277 images de tâche sont absentes de l'hôte.** Aucune cellule n'est un sous-ensemble
   d'un dépôt : une cellule vaut un dépôt entier (34 à 60 tâches). Même le dépôt dont une image est
   présente — `django/django`, 40 tâches — est incomplet à 39 images près. **Aucune cellule ne peut
   donc être menée de bout en bout sur cet hôte**, quel que soit le temps qu'on y mettrait.
2. **La tâche dont l'image est présente n'a pas été exécutée, par décision de périmètre.** C'est le
   point désagréable à écrire : `django__django-7530` *aurait* pu tourner. Le périmètre retenu pour
   ce ticket est « machinerie + non-go explicite » ; une seule tâche sur 3 324 cellules ne produit
   aucun agrégat comparable et n'aurait pas changé le verdict. Ce n'est pas une limite de l'outil,
   c'est un choix, et il est daté ici.
3. **Le grader n'est pas le blocage.** L'image `te136-grader:3.0.0` existe localement (171 285 206 o,
   vérifié) et embarque `swebench==3.0.0` ; le grading tourne **dans ce conteneur**, comme le fait
   déjà `experiments/scripts/check_te_grading_control.py`. Grader la tâche présente est donc une
   **étape suivante disponible**, pas une impossibilité. Ce que la machinerie de grading de #159
   ajoute est la lecture du verdict par tâche, pas le grading lui-même : il reste au runner du
   driver (`te_harness/swebench.py::_grade`), qui n'a pas tourné ici.

**Limite d'hôte à déclarer, pas un verdict :** `TE_SWEBENCH_REPO` n'est pas défini dans cet
environnement, et `te_harness/swebench.py` refuse alors de deviner (`_import_swebench` lève). C'est
une lacune de configuration de cette machine, à corriger avant toute exécution de cellule ; elle ne
dit rien du corpus.

### L'arithmétique de l'espace

| Mesure | Valeur | Base |
| --- | --- | --- |
| Image de tâche présente | 1 211 737 920 o ≈ **1,13 Gio** | `docker image inspect … --format '{{.Size}}'` |
| Espace disponible dans la VM Docker | **82 Go** (147 Go au total, 58 Go utilisés) | `docker run --rm --network none --entrypoint df te136-grader:3.0.0 -h /` |
| 276 images restantes, à la taille mesurée | ≈ **311 Gio**, soit ~3,8× l'espace disponible | 276 × 1,13 Gio |
| 276 images restantes, à l'hypothèse de travail ~4,5 Go | ≈ **1,2 To** | chiffre de travail du brief #159 |

Les deux colonnes disent la même chose : le corpus ne tient pas dans la VM actuelle, ni avec la
taille mesurée d'une image ni avec l'hypothèse de travail. Le chiffre de 66 Gio libres cité avant la
panne de la VM est périmé ; la mesure ci-dessus le remplace.

## 2. La machinerie livrée

| Module | Rôle |
| --- | --- |
| `experiments/te_harness/four_arm_qualification.py` | Le runner : ordre du manifeste, fenêtre courte et consécutive (`--tasks`), préflight d'images tâche par tâche, comptage des conversations, état de reprise, lecture du grading, cycles et livraison ultérieure, commande du driver, verdict de campagne et verdict technique distincts |
| `experiments/te_harness/qualification_report.py` | Le rapport : saturation, granularité, comptabilité, grading, dimensions, chacun mesuré ou nommé non mesuré |
| `experiments/te_harness/documents.py` | La lecture et l'écriture byte-stables des deux documents, en un seul endroit : un fichier illisible n'y est jamais un fichier absent |
| `experiments/tests/test_four_arm_qualification.py` | 38 tests : préflight, admission par tâche, conversations, terminalité, reprise, grading, cycles, fenêtre courte, verdicts |
| `experiments/tests/test_qualification_report.py` | 26 tests : marquage, forme des chiffres, absence d'arbre, dimensions, grading, cellule de bout en bout, reproductibilité du document commité |

Sept propriétés, chacune testée :

1. **L'ordre du manifeste est asserté, pas supposé.** `docs/benchmark/te-workload-136/manifest.json`
   et `experiments/workloads/swebench.json` doivent décrire la même campagne — mêmes dépôts, mêmes
   identifiants, même ordre, mêmes seeds, mêmes bras que `mechanism_arms.FOUR_ARMS`, et le même
   `image_tag` que celui que le harnais nomme. Un ordre différent est un refus (`selection-drift`)
   avant toute cellule.
2. **Le préflight n'utilise que `docker image inspect`, qui ne peut pas tirer d'image — et il
   tourne à CHAQUE tentative, reprise comprise.** `_start` fait un `docker run` nu, et `docker run`
   *pull* silencieusement en cas d'absence. Le préflight ne peut donc pas être un contrôle unique
   posé au début de la campagne : la reprise d'une cellule interroge de nouveau le démon sur
   exactement les tâches qu'elle s'apprête à confier au driver, et une image disparue entre deux
   invocations devient un refus, jamais un tirage. **L'admission est par tâche, plus par
   cellule** : une image absente laisse sa tâche `pending` avec son motif, et ses voisines de
   cellule sont exécutées. La cellule ne peut toujours pas s'annoncer `executed` avec ce trou —
   c'est la cellule qui porte le verdict, pas la tâche. Régression :
   `test_a_task_whose_image_is_absent_stays_pending_while_its_neighbours_run`, avec
   `test_a_resumed_cell_whose_image_is_gone_is_refused_before_the_executor_runs`.
3. **Une conversation par tâche, comptée depuis la trace.** `comparative.conversations_in_trace`
   compte les marqueurs `system`/`init` du CLI. Le comptage porte sur **toute la cellule**, pas sur
   les seules tâches restantes : le répertoire de run d'une tâche déjà finie est encore là, et le
   résoudre contre une liste plus étroite le transformerait en `unattributed-run` — c'est
   exactement le refus fabriqué que
   `test_resuming_a_partial_cell_runs_the_unfinished_ones_and_no_others` reproduit désormais. Une
   tâche à deux répertoires de run est `second-attempt` (le retry que #154 supprime) ; un répertoire
   qui ne nomme aucune tâche de la sélection est `unattributed-run`. Aucun des trois n'est moyenné.
4. **La reprise est terminale dans les deux sens.** L'état est écrit par tâche, atomiquement
   (`.tmp` puis `os.replace`). Reprendre une cellule finie n'exécute rien. Une tâche qui a **dépensé
   sa conversation** est terminale, quel que soit le motif du refus — `multi-conversation`, mais
   aussi une conversation dont la ligne n'existe pas (`ungraded`) : #136 dit « sans seconde
   tentative ni retry », donc la re-proposer serait le retry. Une tâche qui n'a **rien** dépensé
   (image absente) reste `pending` et sera représentée. Régressions :
   `test_a_task_that_consumed_a_conversation_is_terminal_and_never_retried` et
   `test_a_task_that_consumed_no_conversation_is_offered_again`.
5. **Le grading est lu, jamais inventé.** Pour chaque tâche exécutée, le runner relit le `row.json`
   que le driver a persisté (`read_grading`) et distingue trois états : `official` (le rapport
   `get_eval_report` du grader officiel), `stated` (une ligne qui affirme un verdict sans rapport
   officiel — un stub), et rien du tout. Un verdict seulement *affirmé* ne qualifie pas une
   campagne. Une tâche avec une conversation et sans ligne gradée est refusée **et terminale** :
   rejouer serait une seconde tentative. Régressions :
   `test_an_executed_task_records_the_grading_verdict_the_row_carries`,
   `test_a_row_that_only_states_a_verdict_is_graded_but_not_by_the_official_grader`,
   `test_a_task_with_a_conversation_and_no_graded_row_is_refused_and_not_retried`.
6. **Plusieurs cycles, et livraison ultérieure.** `--cycles n` découpe la sélection en fenêtres
   consécutives qui la couvrent une fois (`cycle_windows`), et chaque fenêtre est une invocation du
   driver sur la **même** racine de cellule : rien ne passe `--fresh`, donc le second cycle hérite de
   ce que le premier a replié. La livraison d'une tâche tardive est lue sur sa ligne
   (`cards_injected`/`code_memory_injected_chars`), et un cycle tardif qui n'a rien livré est un refus
   nommé (`later-delivery`), pas un zéro silencieux. Régressions :
   `test_the_selection_is_split_into_consecutive_cycles_that_cover_it_once`,
   `test_a_campaign_runs_one_driver_call_per_cycle_and_delivers_in_the_later_one`,
   `test_a_later_cycle_that_delivered_nothing_is_named`.
7. **Le verdict suit la preuve, il ne la précède pas.** `campaign_qualified` est **calculé** :
   sélection entière, images présentes, cellules exécutées, chaque tâche gradée par le grader
   officiel, aucune ligne marquée développement, plusieurs cycles avec livraison ultérieure. Chaque
   précondition manquante devient une entrée de `campaign_reasons`. Le document est donc **capable
   de dire `true`** — `test_a_campaign_that_meets_every_precondition_can_be_qualified` le prouve — et
   il dit `false` aujourd'hui avec ses trois motifs. Une fenêtre courte (`--tasks n`) porte un
   second verdict, `technical_qualified`, calculé sur ses propres conditions : un dépôt, quatre
   bras, un seed, plusieurs cycles, toutes ses tâches gradées, livraison tardive observée. Les deux
   ne se remplacent pas : `test_a_short_window_of_one_repo_can_be_technically_qualified` montre une
   fenêtre techniquement qualifiée dont `campaign_reasons` vaut `["short-window"]`. Régressions :
   `test_todays_run_reaches_no_qualification_and_publishes_a_reason_per_blocker`,
   `test_a_development_run_is_never_a_qualification_even_when_everything_else_holds`.

Le reset du code est structurel : chaque tâche tourne dans son propre conteneur, créé neuf, donc
aucun patch ne survit à la tâche suivante. Ce que l'état ajoute, c'est la **preuve** que la campagne
n'en est pas sortie : une seule entrée par tâche, portant le `base_commit` que la sélection gèle pour
elle. Deux entrées, ou un autre commit, sont un refus (`patch-accumulation`).

Le mode est celui de #157, sans second système : `campaign` est le défaut, `--development` est
explicite. Le driver reçoit `--development` **seulement** quand il est demandé — un runner qui
l'appendait toujours ne pourrait jamais produire de résultat qualifié, et le non-go serait une
constante déguisée en constat. Avec `--development`, la matrice est **toujours** interrogée
(`campaign=True`), le refus est **toujours** annoncé avec son propre motif, et les lignes sont
écrites sous `<bras>--development` avec `qualification=development` ; `aggregate.py
--include-development` refuse l'index canonique de son côté, et le rapport refuse ici un agrégat
officiel contenant une ligne marquée.

## 3. Saturation — décision du 8 décembre 2026

L'instrument est `experiments/scripts/diagnose_code_memory_stock.py`, et il ne replie rien lui-même : il
pilote `replay_vibe_digest` sur un **journal d'appels du proposeur enregistré**
(`--calls optimizer_calls.jsonl`) et un `code_memory_state.json` sauvegardé. Un fournisseur scripté
n'écrit ni l'un ni l'autre, et aucune cellule n'a tourné ici : il n'existe donc aucun cycle à mesurer.

| Indicateur demandé | État | Motif |
| --- | --- | --- |
| Plafond de 16 000 caractères | **mesuré** : 16 000 | constante produit (`tokeneconomizer/code_memory/digest.py::BUDGET`), pas une mesure de ce run |
| Volume de code avant/après rétention | **non mesuré** | `diagnose_code_memory_stock._tick_rows` en a le producteur, mais il exige le journal d'appels payant |
| Nombre **et proportion** de sessions saturées | **non mesuré** | le nombre a un producteur (`replay_vibe_digest.measures()` → `sessions_over_budget`) ; la **proportion n'a aucun producteur** dans le dépôt |
| Observations et symboles écartés, volume et motif | **non mesuré** | `discarded_observations`, `discarded_refs`, `discarded_comment_chars` existent dans `measures()`, même corpus requis ; **aucun producteur ne compte les symboles écartés** |
| Part des preuves écartées encore valides à l'instant du cycle | **non mesuré** | seul le garde de `replay_digest_variants` le fait, sur un corpus de rejeu ; ce run n'a pas de cycle |
| Concentration par fichier, part du plus gros fichier | **non mesuré — aucun producteur** | aucun module du dépôt ne calcule la concentration par fichier ; c'est le trou nommé par `digest-variants-130:394` |
| Saturation du budget **vs** taille du prompt effectivement envoyé après déduplication | **non mesuré** | les deux moitiés sont instrumentées différemment (l'une par `measures()`, l'autre par `prompt_chars` de `diagnose_code_memory_stock`) et aucune n'a tourné |
| Validité du stock en **fin de série** | **non mesuré** | dérivable de la dernière ligne de flux quand un run en écrit une (`injectable`, `stale_facts`) ; aucun flux n'existe ici. Ce n'est **pas** la part des preuves écartées encore valides à l'instant du cycle, et le rapport garde les deux entrées séparées |

Soit **7 trous de saturation** dans `report.json`.

## 4. Granularité des preuves

| Indicateur demandé | État | Motif |
| --- | --- | --- |
| Propositions, admissions, refus (par motif), cartes livrées, jetons injectés | **non mesuré** | sommables sur `code_memory.ledger.per_task` (la base qui s'additionne) quand un flux existe ; aucun flux ici |
| Preuves fichier vs symbole proposées / admises / refusées / livrées | **non mesuré** | le registre compte propositions, admissions et refus, et **ne porte aucun champ disant si la preuve était fichier ou symbole** ; le type de preuve vit sur le fait (`code_memory/proof.py`) et n'est jamais persisté par cycle |
| Lectures intégrales vs partielles | **non mesuré** | `digest._entry` n'émet pas de liste de symboles pour une lecture complète, contrairement à `_fragment` |
| Preuves encore valides à l'instant du cycle | **non mesuré** | même garde (`replay_digest_variants`) sur un corpus de rejeu |

Ce qui **est** dérivable d'un run réel, et que le module calcule déjà : propositions, admissions,
refusés par motif, cartes livrées et jetons injectés, sommés sur `ledger.per_task` — jamais les
totaux courants `cards_injected`/`proposer_tokens` qui double-comptent quand on les somme sur un
flux. `proposals` est **dérivé** par le produit (`admitted + somme(refusals)`), pas lu comme un
compteur du fournisseur. Soit **8 trous de granularité**.

## 5. Comptabilité et grading

`report.json` sépare ce qui est dérivable de ce qui ne l'est pas :

- **dérivable** : les compteurs propres aux lignes (`opt_tokens`, `cards_injected`, `resolved`) ;
- **non dérivable ici** : le coût, et jusqu'au **nombre de lignes**. La racine de résultats n'existe
  pas : `accounting.rows` est donc `non mesuré` avec son motif, et non `mesuré : 0`. C'est le même
  fait que celui que l'agrégat officiel appelle « l'absence d'un run », et il ne peut pas être un
  zéro dans une section et une absence dans la suivante. **4 trous de comptabilité.**
- **grading** : les cinq chiffres (gradées, non gradées, gradées par le grader officiel, résolues,
  marquées développement) sont **mesurés à 0** — sur les enregistrements par tâche du document de
  run, qui dit qu'aucune tâche n'a été lue. Un zéro mesuré sur « aucune ligne lue » est un fait ;
  le motif du non-go est publié séparément, dans `campaign_reasons` (code `grading`).

**Un fournisseur scripté ne mesure ni la résolution d'un modèle ni le coût fournisseur** (spec
#136). Cette page mesure donc la **couche** — le harnais, ses traces, sa comptabilité d'événements —
et rien de la valeur d'un modèle. Aucune conclusion de rentabilité ne peut en être tirée.

## 6. Les trois dimensions de #136 : cycle, dépôt, langage

#136 demande de mesurer « par cycle, dépôt et langage ». Le rapport publie désormais les trois
comme lignes propres (`dimensions`), au lieu de les laisser hors du décompte :

| Dimension | État | Producteur manquant |
| --- | --- | --- |
| Par dépôt | **non mesuré** | une ligne par tâche, groupée par la table tâche → dépôt du manifeste gelé (recopiée dans le document de run) ; sans ligne, le compte de la sélection n'est pas une mesure du corpus |
| Par cycle | **non mesuré** | le `cycle` par tâche de l'état de reprise (`<state_root>/<bras>/<cellule>.json`), joint aux lignes par ce rapport, ou un champ `cycle` sur la ligne |
| Par langage | **non mesuré — aucun producteur** | aucune table dépôt → langage n'existe dans le dépôt, ni dans le manifeste, ni dans une ligne SWE-bench ; une table inventée ici serait celle de ce rapport, pas celle du workload |

Ce qui **est** mesuré dans cette section : `selection_tasks`, le nombre de tâches par dépôt de la
**sélection gelée** (277 : Django 40, Matplotlib 34, scikit-learn 60, Sphinx 44, SymPy 60, xarray
39). C'est une mesure du document figé, pas du corpus. **3 trous de dimension.**

## 7. Le verdict, et ce qui le ferait basculer

`campaign_qualified: false`, et `report.json` → `campaign_reasons` porte les trois motifs mesurés :

| Code | Ce qu'il dit |
| --- | --- |
| `images-absent` | 276 images de tâche absentes ; aucune cellule qui en contient une n'a été tentée |
| `cells-not-executed` | 72 des 72 cellules ne sont pas exécutées |
| `grading` | 0 tâche exécutée lue pour un verdict de grading : une tâche que personne n'a gradée est non résolue, pas résolue |

Le verdict **n'est pas une constante** : il devient `true` quand, et seulement quand, la sélection
**entière** est mesurée et que toutes les préconditions du §2.7 tiennent — 277 images présentes,
72 cellules exécutées, chaque tâche à une conversation, chaque ligne gradée par le grader officiel,
aucune ligne marquée développement, ≥ 2 cycles avec au moins une livraison dans le cycle tardif,
mode `campaign`. `experiments/tests/test_four_arm_qualification.py` exerce ce cas sur une sélection
réduite, avec un exécuteur scripté : c'est la machinerie qui est prouvée, jamais une exécution du
corpus.

## 8. Reproduire

```bash
# le plan, le préflight et le verdict, sans conteneur ni appel modèle (sortie 2 = preuve insuffisante)
PYTHONPATH=experiments:. python3 -m te_harness.four_arm_qualification \
  --dry-run --cycles 2 --state-root /tmp/te159-run/state --results-root /tmp/te159-run/results \
  --out docs/benchmark/qualification-159/qualification-run.json

# le rapport machine, bâti sur la racine de résultats ci-dessus (qui n'existe pas)
PYTHONPATH=experiments:. python3 -m te_harness.qualification_report \
  --results-root /tmp/te159-run/results \
  --run docs/benchmark/qualification-159/qualification-run.json \
  --out docs/benchmark/qualification-159/report.json

# les tests, hors ligne, gratuits
PYTHONPATH=experiments:. python3 -m pytest experiments/tests/test_four_arm_qualification.py \
  experiments/tests/test_qualification_report.py -q
```

### La qualification technique courte, et les images qu'elle demande

L'arbitrage du 11 décembre 2026 sépare deux mesures. La qualification technique courte prend **un
dépôt**, **quatre bras**, **un seed**, une **fenêtre consécutive** de dix tâches coupée dans l'ordre
du manifeste (`--tasks 10`), et **deux cycles** : 40 conversations, pas 3324. Elle se prépare image
par image — `docker image inspect` ne tire rien, donc une image absente laisse sa tâche `pending`
avec son motif et ses voisines tournent :

```bash
PYTHONPATH=experiments:. python3 -m te_harness.four_arm_qualification \
  --repo django/django --tasks 10 --seed 0 --cycles 2 --development \
  --state-root /tmp/te159-short/state --results-root /tmp/te159-short/results \
  --tasks-file /tmp/te159-short/tasks.json --out /tmp/te159-short/run.json
```

`--development` est le mode de #157 : la voie n'est pas qualifiée pour une campagne et chaque ligne
porte `qualification=development`. C'est une identification, pas une revendication. Le verdict de la
fenêtre est `technical_qualified`, distinct de `campaign_qualified`, qui reste faux
(`campaign_reasons: ["short-window"]`).

Les images s'attestent **progressivement**, pour les dix tâches de la fenêtre seulement : ni les
277, ni un `docker pull` implicite. Si l'espace manque, libérer une image ciblée après sauvegarde de
ce qu'elle a produit est une décision d'opérateur ; le runner ne nettoie rien, ne tire rien, ne
reconstruit rien. La campagne complète (277 tâches × 4 bras × 3 seeds) reste une mesure séparée,
sur une machine adaptée, après validation du budget : la fenêtre courte ne la remplace pas et ne la
préjuge pas.

Mesuré le 11 décembre 2026 : **60 passed** pour les deux fichiers ci-dessus, et **3 867 passed,
55 skipped** pour la suite entière, exécutée hors ligne (`--network none`, utilisateur 65534) dans
un vrai clone monté en lecture seule sous l'image `te-148-offline-tests` :

```bash
git clone --no-hardlinks <dépôt> te-clones/fix136 && cd te-clones/fix136
git checkout fix/136-153-review
docker run --rm --user 65534:65534 --network none \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  -v "$PWD:/workspace:ro" --tmpfs /tmp:exec,size=2g \
  -w /workspace te-148-offline-tests \
  python -m pytest -o addopts= -q -p no:cacheprovider
```

**Ce qui se reproduit à l'octet :** `report.json`. Il ne dépend que du document de run commité et de
l'**absence** de la racine de résultats (le rapport n'écrit aucun chemin), et
`test_the_committed_report_is_reproducible_from_the_committed_run_document` le régénère et compare
les octets.

**Ce qui ne se reproduit pas ailleurs, et pourquoi :** les chiffres de `qualification-run.json` sont
une **mesure de l'inventaire d'images de cet hôte** — 1 présente sur 277, démon 29.5.2, plus la
taille d'image du §1. Le même commandement sur un hôte dont le magasin d'images diffère produit
d'autres nombres, et c'est le résultat correct : le document dit ce qu'il a trouvé là où il a
tourné, pas ce qu'un autre hôte devrait trouver. Le reste du document — ordre, bras, seeds,
3 324 cellules tâche×bras×seed, 72 cellules — se recalcule à l'identique depuis le manifeste gelé.

Un *worktree* n'est pas un clone valide pour la suite : son `.git` est un fichier pointeur qui sort
du montage en lecture seule et produit des échecs qui n'existent pas dans un vrai clone.

Pour exécuter réellement une cellule il faut, en plus : les images de tâche du dépôt concerné
(277 × ~1,13 Gio mesuré), `TE_SWEBENCH_REPO` défini, et le fichier de tâches que lit le driver. Le
préflight refusera la cellule tant que la première condition n'est pas remplie.

## 9. Ce que cette page ne dit pas

- Elle **ne qualifie pas** 277 tâches : 0 cellule a tourné, et le mode développement est
  explicitement non qualifiant (`experiments/qualification.json` garde
  `claude/te_harness.swebench:make_runner/historical-no-plugin` à `qualified: false`).
- Elle **ne publie aucun agrégat** : un agrégat officiel bâti sur des lignes marquées développement
  est refusé par le rapport, et l'agrégat vide est `insufficient_evidence`, pas « effet nul ».
- Elle **ne supprime aucune tâche** : les 276 tâches sans image sont nommées une par une dans
  `qualification-run.json`, et aucune n'est exclue du dénominateur.
- Elle **n'invente aucun chiffre de saturation, de granularité, de dimension ou de coût** :
  **23 trous nommés** dans `report.json` — 7 saturation, 8 granularité, 4 comptabilité,
  3 dimensions, 1 marquage — chacun avec son producteur manquant. La liste est collectée par
  `_holes`, qui parcourt `SECTIONS`, et un test vérifie que les deux ensembles coïncident : une
  grandeur ajoutée au document ne peut pas atterrir hors de la liste.
- Elle **ne mesure rien de l'exécution** : aucune tâche n'a de conversation, donc la cellule n'a ni
  traces ni lignes ; `grading` est mesuré à 0 sur un ensemble vide d'enregistrements, pas sur un run.
