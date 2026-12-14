# Qualification technique des quatre bras (#159)

Statut : **fenêtre courte exécutée — quatre bras, un dépôt, seed 0, dix tâches consécutives,
quarante conversations, une par tâche, sans retry. Zéro cellule qualifiée : le grading n'est
pas mesuré sur cet hôte.**

Le 11 décembre 2026 cette page publiait un refus de périmètre : 1 image présente sur 277,
0 cellule exécutée. L'hôte a changé. Les **dix premières tâches Django de l'ordre TE gelé**
ont leurs images officielles, la CLI Vibe 3.2.1 s'exécute dans ces images, et un fournisseur
factice répond en conteneur sur le réseau du run. La fenêtre a donc tourné — et ce qu'elle a
mesuré, comme ce qu'elle n'a pas pu mesurer, est publié ci-dessous.

La règle de `docs/benchmark/digest-variants-130/README.md:394` s'applique sans exception : un
chiffre sans producteur est publié **non mesuré**, avec le producteur qui lui manque, jamais
comme un zéro. Un chiffre **mesuré** est calculé sur un artefact qui existe, et le chemin de
cet artefact est nommé.

Documents machine : [`qualification-run.json`](qualification-run.json) (plan, préflight,
conversations, refus, cycles, livraison, grading, et les deux verdicts de campagne et technique) et
[`report.json`](report.json) (mesuré / non mesuré, et le **second verdict** — la parité avec le
plugin natif, §8), tous deux générés, sans horodatage et
reproductibles (§9). Aucune figure n'y est écrite à la main.

**Les noms que ces documents portent sont ceux de leur run.** Le run a tourné le 14 décembre 2026 sur
`039109a`, avant que #189 ne renomme Knowledge en **Code Memory** sans alias. Ses bras s'appellent
donc `knowledge-only` et `knowledge-microskills`, et ses lignes portent
`knowledge_injected_chars` — les noms d'aujourd'hui sont `code-memory-only`,
`code-memory-microskills` et `code_memory_injected_chars` (`CLAUDE.md`). Les deux fichiers sont des
enregistrements, pas des vues d'arbre : ils ne sont pas réécrits, et un lecteur qui cherche un bras
dans le dépôt fait la correspondance lui-même — rien dans le produit ne la fait pour lui.

## 1. Ce que l'hôte sait faire — établi dans cet ordre, avant d'exécuter

| Capacité | Verdict | La mesure |
| --- | --- | --- |
| **(a)** Construction de l'image native (`docker_native/image.py`) | **impossible** | La base épinglée (by digest) `python:3.12-slim@sha256:5b5fe805…` est **absente** : `docker image inspect` → `No such image`. Aucune image `python:*` locale. Le build fait `pip install --no-cache-dir "mistral-vibe==3.2.1"`, qui exige le registre. 13 images locales au total, un tirage nouveau est bloqué. |
| **(b)** Le chemin de grading officiel (`swebench.py::_grade`) | **impossible** | `docker image inspect te136-grader:3.0.0` → `No such image` (elle existait le 11 décembre, elle n'est plus là) ; `import swebench` dans le venv → `ModuleNotFoundError` ; `TE_SWEBENCH_REPO` non défini. |
| **(b′)** Le profil dérivé ADR-0007 | **ne remplace pas (b)** | La table dérivée existe (277 lignes, lue sur cet hôte). Elle corrige les **deux listes scorées d'une seule instance** et l'`eval.sh` qu'elle produit est *identique octet pour octet* à l'original : le scoring passe toujours par `swebench==3.0.0`'s `make_test_spec` + `get_eval_report`. Sans le paquet, le profil dérivé ne produit aucun verdict. C'est la découverte de cette session, et elle contredit la page du 11 décembre. |
| **(c)** Les quatre bras du harnais historique (#154) | **exécutables** | L'arbre Linux `/Users/damien/vibe-linux` (interpréteur ELF x86-64, `mistral_vibe-3.2.1.dist-info`) **s'exécute dans l'image officielle** : `docker exec … vibe --version` → `vibe 3.2.1`. Les 10 images des tâches sont présentes, le préflight le confirme (`present: 10`, `required: 10`, `missing: 0`). |

Deux propriétés de l'hôte ont décidé la forme du run, toutes deux mesurées :

- **le pont par défaut n'a aucune route** : depuis un conteneur, `host.docker.internal`
  résout (`192.168.65.254`) puis `Network is unreachable`. Le fournisseur ne peut donc pas
  être un processus hôte ; il est un **conteneur**, sur le réseau du run, joint par son alias
  `provider` depuis la tâche et par `127.0.0.1:<port>` publié depuis les mécanismes hôte ;
- **conteneur à conteneur fonctionne** sur un réseau utilisateur créé pour le run
  (`HTTP 200` mesuré dans les deux sens), et c'est la seule voie.

## 2. Ce qui a été exécuté

Fenêtre : `django/django`, **les dix premières tâches de l'ordre TE gelé**, seed 0, quatre
bras, **deux cycles consécutifs de 5 + 5**. Une conversation par tâche, sans seconde tentative.

| Geste | Résultat mesuré | Artefact |
| --- | --- | --- |
| Cellules planifiées | **4** (4 bras × 1 dépôt × 1 seed) | `qualification-run.json → totals.cells` |
| Cellules-tâches du scope | **40** (10 tâches × 4 bras × 1 seed) | `totals.task_cells` |
| Images de tâche requises / présentes / absentes | **10 / 10 / 0** | `preflight` (`docker image inspect`, jamais un tirage) |
| Conversations tenues | **40**, soit **10 par cellule**, `missing: []` | `cells[].conversations.observed` |
| Tâches à plus d'une conversation | **0** (aucun `second-attempt`) | `cells[].conversations.per_task` |
| Cellules exécutées (verdict du runner) | **0** | `totals.cells_executed` |
| Tâches gradées | **0** sur 40 lues | `grading` |
| Requêtes auxquelles le fournisseur a répondu | **126** = 40 × 3 (conversations) + 6 (ticks) | `provider/requests.jsonl` du run |

Une conversation = **3 tours et 3 requêtes** au fournisseur (`requests.jsonl` par run) : un
`file_system.bash` réel qui écrit un marqueur dans `/testbed`, une lecture réelle d'un fichier
du checkout de la tâche, puis l'arrêt. Le diff qui en sort est réel et petit :

```diff
diff --git a/TE_VIBE_PROBE.md b/TE_VIBE_PROBE.md
new file mode 100644
+TokenEconomizer historical Vibe SWE-Bench probe: this run attempted no fix.
```

**Traces natives conservées par tâche** (sous `results/<bras>--development/django_s0/<run>/`) :
`transcript.jsonl`, `vibe-trace.jsonl`, `vibe-exports.jsonl`, `vibe-export/` (le journal de
session que la CLI écrit elle-même), `run_config.json`, `model_patch.diff`, `eval.log`,
`row.json`. Ce sont des sorties de run : elles restent hors de git (`.gitignore`), et les
chemins ci-dessus sont ceux de cet hôte.

## 3. Le grading : non mesuré — et c'est la limite de comparabilité

Les 40 tâches portent `eval_report: {"grading_unavailable": …}` et `resolved: false`, avec
`grading.tasks_read: 40`, `graded: 0`, `ungraded: 40`, `graded_by_official_grader: 0`.

> **Aucun chiffre de cette page n'est comparable à un score SWE-bench publié.** `resolved`
> vaut 0 ici parce que **rien n'a été gradé**, pas parce que quarante tâches ont échoué. Un
> run gradé par le profil dérivé ne serait comparable qu'à un autre run gradé par ce même
> profil, et aucun des deux ne l'est avec une figure officielle (ADR-0007).

Producteur manquant, nommé : `swebench==3.0.0` (`swebench.harness.test_spec.test_spec` et
`swebench.harness.grading.get_eval_report`), atteint soit par un checkout désigné par
`TE_SWEBENCH_REPO`, soit par l'image `te136-grader:3.0.0` ; dans les deux cas il faut le
registre, qui est fermé ici. Le harnais enregistre ce refus **sur la ligne** (`_grade` →
`grading_unavailable`, un des `UNGRADED_MARKERS`) au lieu de mourir avant la première cellule :
c'est ce qui permet à la fenêtre de publier ses conversations.

Ce que la fenêtre **n'a pas** fait, et ne prétend pas : elle n'a pas exécuté `eval.sh`, elle
n'a pas de `patch_successfully_applied`, elle n'a pas de `FAIL_TO_PASS` vérifié. Une tâche
non gradée est non résolue, et elle reste dans le dénominateur.

## 4. Cycles du proposeur, et la livraison qui n'a pas eu lieu

Cadence inchangée : `PROPOSE_EVERY = 5` (`te_bench/mechanism_arms.py`), un tick après cinq
conversations finies. Mesuré sur les lignes, bras par bras :

| Bras | Conversations | Ticks du proposeur | Tokens du proposeur | Cartes livrées |
| --- | --- | --- | --- | --- |
| `baseline` | 10 | **0** (bras sans proposeur) | 0 | 0 |
| `inject-only` | 10 | **2** | 18.0 + 18.0 | 0 |
| `knowledge-only` | 10 | **2** | 18.0 + 18.0 | 0 |
| `knowledge-microskills` | 10 | **2** | 18.0 + 18.0 | 0 |

Les ticks tombent sur les 5ᵉ et 10ᵉ conversations de chaque bras apprenant : `optimizer_tokens`
passe de 0 à 18.0 exactement là. C'est la mesure que la page #166 lisait comme un échec
(`last_propose` avancé, `opt_tokens` à 0) ; ici l'appel **a eu lieu** et a été payé dans la
comptabilité du run.

**La livraison ultérieure n'a pas eu lieu, et ce n'est pas un zéro silencieux.** Le module
scripté répond à un tick avec une liste de candidats **vide** — proposer une carte serait
fournir une preuve que ce module ne peut pas fonder. Rien n'est donc admis, donc rien n'est
livrable : `cells[].delivery` vaut `{"later_tasks": 5, "later_delivered": 0}` sur les quatre
cellules, et `later-delivery` est l'un des motifs du verdict technique (§7).

Producteur manquant pour « une livraison ultérieure » : un module scripté qui fonde une carte
de Code Memory sur la lecture que le relais a réellement observée (la forme de
`tests/drivers/webbench_vibe_local.py`'s `script`). Ce module n'a pas été écrit pour
cette voie, donc **la voie de livraison n'est pas exercée** : c'est un trou nommé, pas une
livraison à zéro.

**Un fournisseur scripté ne mesure ni la résolution d'un modèle ni un coût fournisseur**
(#136). Les tokens ci-dessus sont l'arithmétique du module factice (10 + 2 par requête), pas
l'usage d'un modèle : aucun appel payant, aucune clé réelle, et `run_config.json` porte
`scripted -- no model was called and no vendor cost exists`.

## 5. Persistance, isolation, reprise

| Propriété | Ce qui la prouve |
| --- | --- |
| **Isolation** | Une `vibe-home` et une `vibe-export` par tâche, montées sur `/tmp/vibe-home` et `/tmp/vibe-export`, créées par `vibe.write_config` seul : un provider, un modèle, `disabled_plugins = ["*"]`, télémétrie et mises à jour à `false` — et **aucun plugin installé** (`plugin: absent` sur les 40 lignes, qui est la voie #154). |
| **Persistance entre tâches** | L'état d'apprentissage est celui du driver, à la racine de la cellule : `manual_state/`, `code_memory_state/` (le stock persistant), `code_memory_captures/` (#174/#190). Il survit d'une tâche à la suivante et d'un cycle au suivant. |
| **Reset structurel du code** | Une tâche = un conteneur, créé neuf depuis l'image officielle à son `base_commit` ; aucun patch ne survit. `require_code_reset` n'a rien refusé (aucun `patch-accumulation`). |
| **Reprise** | Relancer la même commande sur les mêmes racines d'état donne `resumed: "already complete"` sur les **4 cellules**, **0 nouvelle conversation** et **40 lignes avant comme après** : une tâche qui a dépensé sa conversation est terminale, quel que soit le refus qui l'a arrêtée. Cette seconde invocation n'a **rien** demandé au démon (elle n'avait rien à tenter, donc rien à tirer) : son document republie le préflight que l'état a enregistré, avec `recorded: true` et `cells_preflighted: 0`. |

## 6. Saturation, couverture des déclarations, comptabilité

Le rapport publie **23 trous nommés**, chacun avec son producteur manquant — 7 saturation,
8 granularité, 4 comptabilité, 3 dimensions, 1 marquage. Ils n'ont pas bougé, et c'est le
résultat correct : ce sont des mesures d'un **arbre de résultats**, or l'arbre de ce run est
une sortie de run, hors de git.

| Indicateur demandé par #136 | État | Producteur manquant |
| --- | --- | --- |
| Plafond du digest (16 000 caractères) | **mesuré : 16 000** | constante produit (`tokeneconomizer/code_memory/digest.py::BUDGET`), pas une mesure de ce run |
| Volume de code avant/après rétention | **non mesuré** | `diagnose_code_memory_stock._tick_rows` exige le journal d'appels du proposeur enregistré |
| Nombre et proportion de sessions saturées | **non mesuré** | `replay_vibe_digest.measures()` pour le nombre ; **aucun producteur** pour la proportion |
| Observations et symboles écartés, volume et motif | **non mesuré** | `measures()` sur le même corpus ; aucun producteur ne compte les symboles écartés |
| Concentration par fichier, part du plus gros fichier | **non mesuré — aucun producteur** | aucun module ne la calcule |
| Propositions, admissions, refus, cartes, jetons injectés | **non mesuré** | une ligne de flux d'une cellule qui a plié ; ici le proposeur n'a rien proposé |
| Preuves fichier vs symbole | **non mesuré** | le registre ne persiste pas le type de preuve par cycle |
| Par dépôt / par cycle / par langage | **non mesuré** (les trois) | une ligne par tâche groupée par le manifeste ; le `cycle` par tâche de l'état ; **aucune table dépôt → langage n'existe** |

Ce qui **est** mesuré dans cette section, et qui n'est pas une constante produit :

- **SHA du pipeline symbolique #138/#190** (exigé par le ticket), lu dans git :
  `bc1a6e8` (Merge #190, capture d'une déclaration à l'instant où l'outil la montre),
  `0568bd6` (Merge #191, alimentation de la voie symbolique),
  `ea1c447` (Merge spec #138, Knowledge n'apprend que des symboles),
  `aa7689f` (le choix de représentation retiré). Le run lui-même a tourné sur `039109a`.
- **Le stock n'a reçu aucune déclaration à admettre** : le relais a bien observé une lecture
  par conversation (le `post_tool` est installé), et les 40 lignes portent
  `knowledge_injected_chars: 0` — mesuré, pas déduit. Aucune carte n'existe, donc la
  saturation du digest et la granularité des preuves n'ont **rien** à mesurer ici : c'est un
  trou, pas un zéro.

## 7. Le verdict, et ce qui le ferait basculer

`campaign_qualified: false` — motifs mesurés : `short-window`, `development-mode`,
`partial-selection`, `cells-not-executed`, `grading`, `development-marked-row`.

`technical_qualified: false` — la fenêtre courte porte son propre verdict, et il refuse pour
trois motifs, dans cet ordre :

| Code | Ce qu'il dit |
| --- | --- |
| `cells-not-executed` | 4 des 4 cellules ne sont pas exécutées : aucune tâche n'a de verdict de grading |
| `grading` | 40 tâches ont dépensé leur conversation et **40 n'ont aucune ligne gradée** |
| `later-delivery` | 5 tâches par cellule sont dans un cycle ultérieur et aucune ne montre de carte livrée |

Le mode est `development` (#157) : `experiments/qualification.json` garde la voie historique à
`qualified: false`, et un run de développement est explicitement non qualifiant. Ce n'est pas
une omission — c'est la seule façon de lancer la voie sans une qualification qui n'existe pas
encore.

Ce qui ferait basculer `technical_qualified` à `true`, et rien d'autre : `swebench==3.0.0`
disponible (verdict officiel par tâche), un module scripté qui fonderait une carte livrable
dans le cycle tardif, et une exécution hors mode développement. Les trois sont des faits sur
l'hôte et sur le module, pas des réglages.

Ce verdict-là est le verdict **technique** de la fenêtre. #159 en demande un second, de nature
différente, pour la parité harnais / plugin natif : il est au §8, il ne le remplace pas et il ne
s'en déduit pas.

## 8. Le second verdict : la parité avec le plugin natif (#156, absorbé ici)

Le dernier point de #159 absorbe #156 — sans considérer ses preuves comme acquises — et demande un
verdict de parité **distinct** du verdict technique, publié dans ce même paquet, sur une seule
séquence commune. Il est dans `report.json → parity` : `verdict: "offline-only"`,
`parity_established: false`, motif `container-level-not-measured`. Ce n'est ni une parité, ni un
zéro : c'est le verdict de ce qui est établi hors ligne et de ce qui n'a pas été mesuré.

**Établi hors ligne, par treize tests**, nommés un par un par leur *node id* dans
`report.json → parity.established.proofs` — pour qu'un lecteur les exécute au lieu de croire le
verdict :

| Ce que les tests comparent | Les tests |
| --- | --- |
| Les **captures** des deux chemins sur la même lecture : même entrée stockée (chemin, offset, lignes, version lue, empreinte du résultat, même table de symboles), même observation retenue sous la même `ref` (`calculator-1/0.0`), même racine attestée, le contrôle négatif d'un stock armé jamais écrit, et un `tool_use_id` répondu une seule fois | `experiments/tests/test_parity_156_captures.py` (5 tests) |
| **Une séquence commune** de douze conversations (`calculator-1` … `calculator-12`), cadence réglée à 5 **dans le test seul** : ticks aux conversations 4 et 9 des deux côtés, entrée du proposeur identique octet pour octet, mêmes admissions puis même refus (`out-of-digest`), même état par `ref` (aucun double apprentissage), même texte livré sur les douze, tick partagé payé une fois | `experiments/tests/test_parity_156_sequence.py` (8 tests) |
| La **reprise** après interruption entre la 8ᵉ et la 9ᵉ conversation, comparée comme résultats observables à un run ininterrompu, et une conversation déjà pliée jamais repliée, reproposée ni repayée | les deux derniers tests du même fichier |

**Non mesuré, avec le producteur qui lui manque** : la parité au niveau **conteneur**. La voie
conteneur du plugin se construit depuis l'image de base épinglée
`python:3.12-slim@sha256:5b5fe805…` (`experiments/docker/pins.json`), que cet hôte n'a pas
(`docker image inspect` → `No such image`) et qu'il ne peut pas tirer. La fenêtre exécutée est la
voie historique (`lane: historical-no-plugin`, `plugin: absent` sur les 40 lignes), donc la moitié
« plugin » d'une comparaison au niveau conteneur n'existe pas ici. Producteur manquant : un hôte qui
détient cette image épinglée, `te_harness.docker_native.image.build()`, puis la même séquence de
douze conversations dans les deux voies conteneur. C'est un trou nommé, publié comme tel.

Les deux défauts de cadence restent ce qu'ils sont : la référence benchmark vaut 5 et le défaut
produit 3, et le test règle 5 sans toucher ni l'un ni l'autre. Le rapport de parité complet, avec ses
écarts légitimes (UUID, transport, clés d'état, structures de reprise) et ses limites, est
[`docs/benchmark/parity-156/README.md`](../parity-156/README.md) : cette page ne le réécrit pas, elle
porte le verdict que #159 doit publier, à côté du verdict technique et non à sa place.

## 9. Reproduire

Le run de cette page (`--tasks 10 --cycles 2`, une conversation par tâche) :

```bash
# l'hôte, mesuré : la CLI Linux (montée dans l'image), la CLI hôte (mécanismes), l'arbre du run
export TE_VIBE_ROOT=/Users/damien/vibe-linux VIBE_BIN=/Users/damien/vibe-linux/bin/vibe
export TE_VIBE_HOST_BIN=/Users/damien/.local/bin/vibe
export MISTRAL_API_KEY=te-scripted-not-a-key          # jamais une vraie clé : le fournisseur est factice
export TE_VIBE_API_BASE=http://127.0.0.1:8125/v1      # les mécanismes, sur l'hôte
export TE_VIBE_CONTAINER_API_BASE=http://provider:8125/v1   # la tâche, par l'alias du réseau
export TE_VIBE_PROVIDER_SCRIPT=$PWD/experiments/docker/scripts/vibe_swebench_probe.py
export TE_VIBE_PROVIDER_IMAGE=te-188-symbolic:latest  # déjà locale : rien n'est tiré
export TE_VIBE_PROVIDER_EVIDENCE=<racine>/provider TE_VIBE_PROVIDER_NETWORK=t159-window
export TE_VIBE_PROVIDER_PORT=8125 TE_VIBE_PROVIDER_NAME=t159-provider-window
export TE_SWEBENCH_GRADING=<la table dérivée ADR-0007, 277 lignes>

cd experiments && python -m te_harness.four_arm_qualification \
  --state-root <racine>/state --results-root <racine>/results \
  --tasks-file <les tâches du manifeste gelé, instance_id + repo + problem_statement> \
  --repo django/django --seed 0 --tasks 10 --cycles 2 --development \
  --agent vibe --runner te_harness.vibe_swebench:make_runner \
  --model deepseek-v4-1-flash-1017 --out qualification-run.json

python -m te_harness.qualification_report --run qualification-run.json \
  --results-root "" --out report.json          # "" : le rapport n'écrit aucun chemin
```

**Ce qui se reproduit à l'octet :** `report.json`, régénéré depuis le
`qualification-run.json` commité **et l'absence de la racine de résultats** ;
`experiments/tests/test_qualification_report.py` le reconstruit et compare les octets.

La seconde invocation de la même commande sur les mêmes racines écrit
`qualification-resume.json` (sortie de run, hors de git) : c'est l'artefact des quatre lignes
« reprise » du §5, et le seul document que cette page cite sans le commiter. La commande
ci-dessus le produit à l'identique.

**Ce qui ne se reproduit pas ailleurs, et pourquoi :** les conversations elles-mêmes. Elles
demandent cet hôte (l'arbre Linux, les dix images, le démon), et le run n'est pas payé deux
fois pour être rejoué. Le document de run dit ce qui a été trouvé là où il a tourné.

La suite complète, mesurée **sur l'hôte dans ce worktree** :
`python -m pytest tests experiments/tests -q -o addopts=""` →
**4 157 passed, 49 skipped** (durée machine-dépendante : 154,73 s ici ; 359,65 s puis 641,22 s
pour deux passes identiques de la vague précédente, dont une après la fusion de
`integration/ordre1-qualification`). Pour la faire tourner dans un **conteneur** monté en
lecture seule, il faut un vrai clone : un *worktree* n'en est pas un valide, son `.git` étant
un fichier pointeur qui sort du montage. Les deux fichiers de la machinerie
(`test_four_arm_qualification.py`, `test_qualification_report.py`) totalisent **74 passed**.

## 10. Ce que cette page ne dit pas

- Elle **ne qualifie pas** 277 tâches : le scope est une fenêtre de dix, sur un dépôt, un seed.
  Les 72 cellules et 3 324 cellules-tâches de la campagne restent hors de ce run.
- Elle **ne publie aucun score** : 0 tâche gradée. Un `resolved` de 0 ici n'est pas un effet
  nul, c'est une absence de verdict.
- Elle **ne mesure aucun effet d'un modèle** : le fournisseur est scripté, il n'apprend rien
  et ne coûte rien. Elle mesure la **couche** — le harnais, ses traces, ses compteurs, sa
  reprise.
- Elle **ne supprime aucune tâche** : les dix tâches de la fenêtre sont nommées une par une
  dans `qualification-run.json`, et celles dont l'image manquerait resteraient `pending` avec
  leur motif, jamais exclues du dénominateur.
- Elle **n'invente aucun chiffre** : 23 trous nommés dans `report.json`, chacun avec le
  producteur qui lui manque, et aucune valeur écrite à la main dans les deux documents.
- Elle **ne publie aucune parité** : le second verdict (§8) est `offline-only` et
  `parity_established: false`, et la moitié conteneur de la comparaison n'est pas mesurée — son
  producteur manquant est nommé, jamais remplacé par un zéro.
- Elle **ne prétend pas que la livraison fonctionne** : les cycles du proposeur sont observés,
  la livraison ne l'est pas, et c'est un motif du verdict.
