# Qualification technique des quatre bras (#159)

Statut : **machinerie livrée, exécution du corpus refusée — preuve insuffisante, 0 cellule exécutée.**

Cette page publie ce que la machinerie des quatre bras mesure réellement, et ce qu'elle ne peut pas
mesurer ici. Elle suit la règle de `docs/benchmark/digest-variants-130/README.md:394` : un chiffre
sans producteur est publié **non mesuré**, avec son motif, jamais comme un zéro.

Documents machine : [`qualification-run.json`](qualification-run.json) (plan et préflight réels) et
[`report.json`](report.json) (rapport, mesuré / non mesuré).

## 1. Ce qui a été exécuté, et ce qui ne l'a pas été

**Exécuté pour de vrai dans cette session :**

| Geste | Résultat mesuré |
| --- | --- |
| Préflight sur les 277 images du manifeste, via `docker image inspect` | **1 présente, 276 absentes** (`django__django-7530` seule), démon Docker 29.5.2 |
| Plan des 72 cellules (6 dépôts × 4 bras × 3 seeds) | 72 cellules, **3 324** cellules tâche×bras×seed |
| Cellules exécutées | **0** |
| Cellules par tâche exécutées | **0** |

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
3. **Le grader n'est pas le blocage.** L'image `te136-grader:3.0.0` existe localement et embarque
   `swebench==3.0.0` ; le grading tourne **dans ce conteneur**, comme le fait déjà
   `experiments/scripts/check_te_grading_control.py` sur cette instance (rapporté par le
   mainteneur ; non ré-exécuté dans cette session). Grader la tâche présente est donc une **étape
   suivante disponible**, pas une impossibilité.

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
| `experiments/te_harness/four_arm_qualification.py` | Le runner : ordre du manifeste, préflight d'images, comptage des conversations, état de reprise, commande du driver |
| `experiments/te_harness/qualification_report.py` | Le rapport : saturation, granularité, comptabilité, chacun mesuré ou nommé non mesuré |
| `experiments/tests/test_four_arm_qualification.py` | 20 tests : préflight, conversations, reprise, reset du code |
| `experiments/tests/test_qualification_report.py` | 16 tests : marquage, forme des chiffres, granularité, comptabilité, cellule de bout en bout |

Quatre propriétés, chacune testée :

1. **L'ordre du manifeste est asserté, pas supposé.** `docs/benchmark/te-workload-136/manifest.json`
   et `experiments/workloads/swebench.json` doivent décrire la même campagne — mêmes dépôts, mêmes
   identifiants, même ordre, mêmes seeds, mêmes bras que `mechanism_arms.FOUR_ARMS`, et le même
   `image_tag` que celui que le harnais nomme. Un ordre différent est un refus
   (`selection-drift`) avant toute cellule, parce qu'une campagne qui tourne dans un autre ordre que
   la sélection figée n'est pas appariable avec elle.
2. **Le préflight n'utilise que `docker image inspect`, qui ne peut pas tirer d'image.** `_start`
   fait un `docker run` nu, et `docker run` *pull* silencieusement en cas d'absence : une image
   arrivée du réseau pendant la tâche serait indiscernable d'une cellule exécutée hors ligne. Le
   préflight répond donc avant, et une image absente devient `insufficient_evidence` nommant
   l'instance. Un démon qui ne répond pas lève `no-docker` : un hôte cassé n'est pas 277 images
   absentes.
3. **Une conversation par tâche, comptée depuis la trace.** `comparative.conversations_in_trace`
   compte les marqueurs `system`/`init` du CLI. Le runner refuse aussi une tâche à deux répertoires
   de run (`second-attempt` : c'est le retry que #154 supprime) et un répertoire qui ne nomme aucune
   tâche de la sélection (`unattributed-run`). Aucun des trois n'est moyenné.
4. **La reprise est idempotente dans les deux sens.** L'état est écrit par tâche, atomiquement
   (`.tmp` puis `os.replace`). Reprendre une cellule finie n'exécute rien ; reprendre une cellule
   partielle n'exécute que les tâches non finies, sans en sauter. Le seul état terminal de succès est
   `executed`, et il n'est posé que sur preuve (une trace qui atteste une conversation).

Le reset du code est structurel : chaque tâche tourne dans son propre conteneur, créé neuf, donc
aucun patch ne survit à la tâche suivante. Ce que l'état ajoute, c'est la **preuve** que la campagne
n'en est pas sortie : une seule entrée par tâche, portant le `base_commit` que la sélection gèle pour
elle. Deux entrées, ou un autre commit, sont un refus (`patch-accumulation`).

Le mode développement est celui de #157, sans second système : le driver reçoit `--development`, la
matrice est **toujours** interrogée (`campaign=True`), le refus est **toujours** annoncé avec son
propre motif, et les lignes sont écrites sous `<bras>--development` avec `qualification=development`.
`aggregate.py --include-development` refuse l'index canonique de son côté, et le rapport refuse ici
un agrégat officiel contenant une ligne marquée.

## 3. Saturation — décision du 8 décembre 2026

L'instrument est `experiments/scripts/diagnose_knowledge_stock.py`, et il ne replie rien lui-même : il
pilote `replay_vibe_digest` sur un **journal d'appels du proposeur enregistré**
(`--calls optimizer_calls.jsonl`) et un `knowledge_state.json` sauvegardé. Un fournisseur scripté
n'écrit ni l'un ni l'autre, et aucune cellule n'a tourné ici : il n'existe donc aucun cycle à mesurer.

| Indicateur demandé | État | Motif |
| --- | --- | --- |
| Plafond de 16 000 caractères | **mesuré** : 16 000 | constante produit (`tokeneconomizer/knowledge/digest.py::BUDGET`), pas une mesure de ce run |
| Volume de code avant/après rétention | **non mesuré** | `diagnose_knowledge_stock._tick_rows` en a le producteur, mais il exige le journal d'appels payant |
| Nombre **et proportion** de sessions saturées | **non mesuré** | le nombre a un producteur (`replay_vibe_digest.measures()` → `sessions_over_budget`) ; la **proportion n'a aucun producteur** dans le dépôt |
| Observations et symboles écartés, volume et motif | **non mesuré** | `discarded_observations`, `discarded_refs`, `discarded_comment_chars` existent dans `measures()`, même corpus requis ; **aucun producteur ne compte les symboles écartés** |
| Part des preuves écartées encore valides à l'instant du cycle | **non mesuré** | seul le garde de `replay_digest_variants` le fait, sur un corpus de rejeu ; ce run n'a pas de cycle |
| Concentration par fichier, part du plus gros fichier | **non mesuré — aucun producteur** | aucun module du dépôt ne calcule la concentration par fichier ; c'est le trou nommé par `digest-variants-130:394` |
| Saturation du budget **vs** taille du prompt effectivement envoyé après déduplication | **non mesuré** | les deux moitiés sont instrumentées différemment (l'une par `measures()`, l'autre par `prompt_chars` de `diagnose_knowledge_stock`) et aucune n'a tourné |

Un chiffre adjacent est réellement dérivable quand un run écrit des flux, et il est publié sous son
propre nom pour ne pas se faire passer pour le précédent : **la validité du stock en fin de série**
(`injectable`, `stale_facts` de la dernière ligne de flux). Ce n'est **pas** la part des preuves
écartées encore valides à l'instant du cycle, et `report.json` le dit dans les deux entrées.

## 4. Granularité des preuves

| Indicateur demandé | État | Motif |
| --- | --- | --- |
| Preuves fichier vs symbole proposées / admises / refusées (motifs) / livrées | **non mesuré** | le registre (`knowledge.ledger.per_task`) compte propositions, admissions et refus, et **ne porte aucun champ disant si la preuve était fichier ou symbole** ; le type de preuve vit sur le fait (`knowledge/proof.py`) et n'est jamais persisté par cycle |
| Lectures intégrales vs partielles | **non mesuré** | `digest._entry` n'émet pas de liste de symboles pour une lecture complète, contrairement à `_fragment` : une lecture intégrale est indistinguable d'un fragment dans ce qui est persisté |
| Symboles effectivement résolubles | **non mesuré** | même absence de producteur par cycle |
| Preuves encore valides à l'instant du cycle | **non mesuré** | même garde que ci-dessus (`replay_digest_variants`) |

Ce qui **est** dérivable d'un run réel, et que le module calcule déjà : propositions, admissions,
refusés par motif, cartes livrées et jetons injectés, sommés sur `ledger.per_task` — la base qui
s'additionne, jamais les totaux courants `cards_injected`/`proposer_tokens` qui double-comptent
quand on les somme sur un flux. `proposals` est **dérivé** par le produit (`admitted + somme(refusals)`),
il n'est pas lu comme un compteur du fournisseur.

## 5. Comptabilité

`report.json` sépare ce qui est dérivable de ce qui ne l'est pas :

- **dérivable** : les compteurs propres aux lignes (`opt_tokens`, `cards_injected`, `resolved`) ;
- **non dérivable ici** : le coût. Aucune ligne ne nomme un identifiant facturé présent dans
  `pricing.MODEL_WEIGHTS`, donc `pricing.effective_tokens` n'a rien à tarifer. Un fournisseur
  scripté ne facture rien.

**Un fournisseur scripté ne mesure ni la résolution d'un modèle ni le coût fournisseur** (spec #136).
Cette page mesure donc la **couche** — le harnais, ses traces, sa comptabilité d'événements — et
rien de la valeur d'un modèle. Aucune conclusion de rentabilité ne peut en être tirée.

## 6. Reproduire

```bash
# le plan et le préflight, sans conteneur ni appel modèle (sortie 2 = preuve insuffisante)
PYTHONPATH=experiments:. python3 -m te_harness.four_arm_qualification \
  --dry-run --state-root /tmp/q159/state --results-root /tmp/q159/results \
  --out docs/benchmark/qualification-159/qualification-run.json

# le rapport machine
PYTHONPATH=experiments:. python3 -m te_harness.qualification_report \
  --results-root /tmp/q159/results \
  --run docs/benchmark/qualification-159/qualification-run.json \
  --out docs/benchmark/qualification-159/report.json

# les tests, hors ligne, gratuits
PYTHONPATH=experiments:. python3 -m pytest experiments/tests/test_four_arm_qualification.py \
  experiments/tests/test_qualification_report.py -q
```

Mesuré le 11 décembre 2026 : **36 passed** pour les deux fichiers ci-dessus, et **3 839 passed,
55 skipped** pour la suite entière, exécutée dans le clone réel monté en lecture seule sous l'image
`te-148-offline-tests` (`--network none`, utilisateur 65534) :

```bash
git clone --no-hardlinks <dépôt> te-clones/te159 && cd te-clones/te159
git checkout -b feature/159-four-arm-qualification origin/feature/159-four-arm-qualification
docker run --rm --user 65534:65534 --network none \
  -e HOME=/tmp -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/workspace:ro" --tmpfs /tmp:exec,size=2g \
  -w /workspace te-148-offline-tests \
  python -m pytest -o addopts='' -q -p no:cacheprovider
```

Un *worktree* n'est pas un clone valide pour cette suite : son `.git` est un fichier pointeur qui
sort du montage en lecture seule et produit des échecs qui n'existent pas dans un vrai clone.

Pour exécuter réellement une cellule il faut, en plus : les images de tâche du dépôt concerné
(277 × ~1,13 Gio mesuré), `TE_SWEBENCH_REPO` défini, et le fichier de tâches que lit le driver. Le
préflight refusera la cellule tant que la première condition n'est pas remplie.

## 7. Ce que cette page ne dit pas

- Elle **ne qualifie pas** 277 tâches : 0 cellule a tourné, et le mode développement est
  explicitement non qualifiant (`experiments/qualification.json` garde
  `claude/te_harness.swebench:make_runner/historical-no-plugin` à `qualified: false`).
- Elle **ne publie aucun agrégat** : un agrégat officiel bâti sur des lignes marquées développement
  est refusé par le rapport, et l'agrégat vide est `insufficient_evidence`, pas « effet nul ».
- Elle **ne supprime aucune tâche** : les 276 tâches sans image sont nommées une par une dans
  `qualification-run.json`, et aucune n'est exclue du dénominateur.
- Elle **n'invente aucun chiffre de saturation, de granularité ou de coût** : 18 trous nommés
  (7 saturation, 8 granularité, 3 comptabilité) dans `report.json`, chacun avec son producteur
  manquant.
