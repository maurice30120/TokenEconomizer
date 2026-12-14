# Réconciliation du corpus Vibe du 6 décembre 2026 — #129

Deux runs du même jour, projet `calculator`, seed 0, Vibe 3.2.1, `deepseek-v4-1-flash-1017`,
2 bras × 21 tâches chacun : `replay-20261206` (le rejeu, **référence** de ce rapport) et
`vibe-full-20261206` (le run d'origine, **diagnostic**, dont les flux se sont arrêtés tôt). Base
`integration/96-vibe-stabilization`. Chaque figure ci-dessous est tracée soit à un champ de
`docs/benchmark/vibe-20261206/manifest.json` — nommé par run —, soit à une colonne de
`index/summary_by_cell.csv` produite par `experiments/scripts/aggregate.py`.

> **Corpus de diagnostic, explicitement non représentatif** (#136). `calculator` est un projet
> mono-fichier, et ces runs sont des runs de fumée historiques : ils attestent que la chaîne
> Vibe → Web-Bench → Code Memory tourne et que ses compteurs se réconcilient. **Ils ne mesurent pas la
> valeur du Code Memory, et aucune figure de ce rapport ne doit être lue comme un gain.** Sur un
> projet dont l'unique source est le fichier que chaque tâche réécrit, « 0 fait admis » est le
> résultat attendu (`experiments/README.md:497`), pas un échec du run.

## 1. Le résultat en une phrase

Les trois enregistrements d'une tâche — sa ligne, le ledger de la série et l'export natif de
l'agent — disent **le même montant** : 0,477627292 USD pour baseline, 0,478812612 USD pour
knowledge-only, plus 0,006829084 USD de proposeur, soit 0,963268988 USD pour le run. Le gate
d'apprentissage, lui, **n'a pas été atteint** : le proposeur a été payé quatre fois pour répondre à
un digest vide, rien n'a été soumis à l'admission, et rien n'a été livré.

## 2. Les deux runs, et la phrase que chacun soutient

Le manifeste atteste **les deux** arborescences, chacune avec son rôle, et aucune phrase de ce
rapport ne les mélange.

| run | `role` | arbre | versionné ? | ce qu'il soutient ici |
|---|---|---|---|---|
| `replay-20261206` | `reference` | `experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017` | **oui** — `runs[replay-20261206]` | les dollars, les deux bases de coût, le gate, les exports natifs, le rejeu du digest |
| `vibe-full-20261206` | `diagnostic` | `experiments/results/vibe-full-20261206/vibe_webbench_deepseekv41flash1017` | **oui** — `runs[vibe-full-20261206]` | les 22 Unreached Tasks et la dépense proposeur non attribuée (§5.5) |

Conséquence, et c'est la raison d'être du second run : **le rejeu ne peut pas démontrer** le
traitement des Unreached Tasks ni l'écart entre une série valide et une dépense totale connue — il
n'a aucune ligne `unreached` (0) et aucune tentative relancée (`superseded` : 0). C'est le run de
diagnostic qui les porte, et le manifeste l'atteste désormais au lieu de le citer de mémoire. Les
deux restent des runs de fumée non représentatifs (#136) : attester un run n'en fait pas une preuve
de valeur.

## 3. Ce que chaque run atteste de lui-même

| fait | `replay-20261206` | `vibe-full-20261206` | source |
|---|---|---|---|
| modèle / provider / backend | `deepseek-v4-1-flash-1017` / `mistral` / `mistral` | idem | `runs[].envelope.{model,provider,backend}` |
| version de l'agent | Vibe 3.2.1 | Vibe 3.2.1 | `runs[].envelope.vibe_version` |
| commit enregistré | `c5c2e01f11…` (« Replay the Vibe benchmark lane onto the realigned base ») | `998fa8b625…` (« fix(vibe): isolate side calls and require session identity ») | `runs[].envelope.source_code.head` |
| empreinte du worktree | `8563a628…` | `19bdce92…` | `runs[].envelope.source_code.worktree_sha256` |
| statut du run | `null` (terminé, 21/21 par bras) | `completed_with_early_stream_stops` | `runs[].envelope.status` |
| révision Web-Bench | `7b31ca2b…` | `7b31ca2b…` | `runs[].envelope.webbench_revision` |
| tarif | 0,30 / 0,007 / 1,20 USD par Mtok, vérifié le 2026-12-06 | idem | `runs[].envelope.pricing` |
| approbation | « Maintainer approved tier 1 of the #92 replay (42 task-runs, ~0.88 USD estimate) » | « User explicitly approved the announced full campaign: j'approuve tout » | `runs[].envelope.approval` |

Les deux commits sont des ancêtres de cette branche. L'empreinte du worktree, elle, se vérifie
différemment dans les deux cas, et le rapport ne les traite pas pareil (`§11` donne la recette) :

* **replay** — l'empreinte enregistrée `8563a628…` **est** le digest de l'arbre commité de
  `c5c2e01`, recalculé champ par champ : le run a tourné sur cet arbre-là, sans différence non
  commitée ni fichier non suivi. L'empreinte est donc reproductible, et le manifeste ne fait pas que
  la citer.
* **diagnostic** — l'empreinte enregistrée `19bdce92…` **n'est pas** celle de l'arbre de `998fa8b`
  (`6cb45658…`). Le worktree de ce run portait au moins une différence non commitée (ou un fichier
  non suivi) qui a disparu : le manifeste *cite* la valeur, il ne la prouve pas. Une attestation est
  une déclaration portant une empreinte, pas une preuve reproductible après coup.
* **Une estimation n'est pas une facture** (`tokeneconomizer/api_pricing.py:1-4`). Tous les dollars
  de ce rapport sont des estimations d'API de référence, jamais des montants facturés.

## 4. AC1 — chaque ligne et chaque tentative rattachée à sa trace native

`manifest.json` porte 84 lignes (42 par run) et **84 tentatives** (57 + 27), chacune avec le chemin
relatif, le `sha256` et le nombre d'octets de sa session native (le digest porte sur les
`journal/*.jsonl` triés : nom, NUL, octets) et le `sha256` de son `export.json`.

| mesure | `replay-20261206` | `vibe-full-20261206` | source |
|---|---:|---:|---|
| lignes | 42 (21 baseline, 21 knowledge-only) | 42 (21 / 21) | `runs[].lines[]` |
| tentatives listées | 57 (29 baseline, 28 knowledge-only) | 27 (22 / 5) | `runs[].lines[].attempts[]` |
| liées à une trace native hachée | **57 / 57** | **27 / 27** | `attempts[].native_trace` non nul |
| pleinement vérifiables (`reason: null`) | **0 / 57** | **0 / 27** | `attempts[].reason` |
| `no-attempt-attestation` | 29 | 27 | idem |
| `root-released` | 28 | 0 | idem |
| `trace-absent` | 0 | 0 | idem |
| `unreached` (tentatives) | 0 | 0 | idem |
| lignes `unreached` | 0 | **22** (4 / 18) | `lines[].reason` |
| attribution `recorded` / `mtime-order` | 21 / 36 | 0 / 27 | `attempts[].attribution` |
| racines attestées encore présentes | 0 / 28 | — (aucune attestée) | `attempts[].root.present` |

Ce que cela veut dire, sans arrondir :

* **Baseline (29 tentatives du rejeu).** Le bras n'installe aucun canal Code Memory, donc le harnais
  n'atteste aucune identité de tentative : aucun des 21 `row.json` ne porte `knowledge_attempts`.
  Les exports existent et sont hachés, mais **quel export appartient à quelle tentative n'est pas
  enregistré** — seul l'ordre des mtime les sépare, d'où `attribution: mtime-order` et
  `reason: no-attempt-attestation` ensemble. C'est exactement le cas que la deuxième phrase de l'AC
  nomme : la tentative est listée, avec sa raison, plutôt que fondue dans un « missing ».
* **Knowledge-only (28 tentatives du rejeu).** Les identifiants, transcripts et racines sont
  attestés (`row.json → knowledge_attempts`). La ligne nomme elle-même la session de sa dernière
  tentative (`knowledge_observed_transcript`), d'où `attribution: recorded` ; les tentatives
  précédentes d'une tâche à deux essais retombent sur l'ordre des mtime. Les 28 transcripts sont sur
  le disque ; **les 28 racines ne le sont plus** (`TE_KEEP_WORKSPACES` n'était pas armé), d'où
  `root-released` : la trace est là, les preuves qu'elle portait ne sont plus re-vérifiables.
* **Run de diagnostic (27 tentatives).** Aucune n'est attestée par une ligne : ce harnais-là
  n'écrivait pas encore `knowledge_attempts`, donc les 27 export sont mappés par mtime et
  `attribution: mtime-order`, chacune avec `reason: no-attempt-attestation`. Et **22 lignes n'ont
  aucune tentative** : le flux s'est arrêté, rien n'a jamais tourné.

Une ligne `unreached` porte sa raison **et** la phrase que le run a écrite lui-même dans
`run_manifest.json → results.stream_stop_details.<bras>` : `reason_text` cite « *Stopped after
task-16 failed both attempts; attempt 1 hit the 240s task deadline and attempt 2 still did not
resolve the Web-Bench checks. Tasks 17-20 were unreachable.* » (baseline, 168 caractères) et
« *Stopped after task-2 failed both attempts. The retry feedback reported the -2 squared test
failure. Tasks 3-20 were unreachable.* » (knowledge-only, 128 caractères). Le writer ne paraphrase
pas cette phrase, il la recopie : la raison d'un arrêt de flux est dans le run, pas dans le
manifeste.

`attempts[].root.rel` est relatif au **répertoire de la tentative** (celui que `source_path` nomme),
comme toutes les autres références d'une tentative : `ws-attempt1`, pas un chemin depuis la cellule.
Un lecteur qui n'a que la ligne résout donc le workspace, le transcript et l'export de la même
façon ; `root.outside_tree` signale le seul cas où aucun chemin relatif ne le peut.

## 5. AC2 — lignes, ledger et export natif réconciliés

### 5.1 Les dollars, agent et proposeur séparés

| | baseline | knowledge-only | source |
|---|---:|---:|---|
| agent (estimation API) | 0,477627292 | 0,478812612 | `runs[replay].summary[].total_known_usd.agent` ; index `sum_api_estimated_cost_usd` |
| proposeur | 0 | 0,006829084 | `runs[replay].summary[].total_known_usd.proposer` ; index `sum_api_estimated_overhead_usd` |
| total | 0,477627292 | 0,485641696 | `runs[replay].summary[].total_known_usd.total` ; index `sum_api_estimated_total_usd` |
| écart knowledge / baseline | — | **+0,008014404 USD (+1,68 %)** | calculé sur les deux lignes ci-dessus |
| **total du run** | | **0,963268988 USD** | somme des deux colonnes `total` |

Le chargeur proposeur ne peut pas se cacher dans la figure de l'agent : `agent_usd` et
`proposer_usd` sont deux colonnes distinctes du manifeste comme de l'index, et leur somme seule fait
`total_usd` (`experiments/tests/test_vibe_row_reconciliation.py:188-193`).

Les deux bras ont résolu **21/21** tâches ; le pass@1 diffère (13 baseline, 14 knowledge-only) mais
le pass@N non. Aucun arbitrage qualité/coût n'est donc possible ici, et aucun n'est tiré.

### 5.2 Valid Series et Total Known Spend

Les deux bases sont publiées côte à côte, par cellule, pour les deux runs —
`runs[].summary[].valid_series_usd` et `.total_known_usd` :

| mesure (`runs[].summary[]`) | replay baseline | replay knowledge | diagnostic baseline | diagnostic knowledge |
|---|---:|---:|---:|---:|
| `n_tasks` | 21 | 21 | 21 | 21 |
| `n_reached` / `n_unreached` | 21 / 0 | 21 / 0 | 17 / 4 | 3 / 18 |
| `n_valid` | 21 | 21 | 17 | 3 |
| `n_trials_total_known` | 21 | 21 | 21 | 21 |
| `n_total_known_incomplete` | 0 | 0 | 0 | 0 |
| `valid_series_usd.total` | 0,477627292 | 0,485641696 | 0,356977348 | 0,060730560 |
| `total_known_usd.total` | 0,477627292 | 0,485641696 | 0,356977348 | 0,060730560 |

**Sur le rejeu, les deux bases coïncident, et c'est une constatation, pas une démonstration** : 21
`row.json` pour 21 tâches comparées (`superseded = 0`), aucune tâche non atteinte (`unreached = 0`),
aucune mesure incomplète (`n_total_known_incomplete = 0`). `aggregate.py --cell-state` le dit ligne
par ligne (`rows=21 compared=21 superseded=0 stream_lines=21 unreached=0 problems=0`), et le
manifeste le répète sans le recalculer.

Là où la distinction **mord**, c'est sur le run de diagnostic, et pas sur les dollars de l'agent (une
tâche non atteinte n'a rien dépensé) mais sur ceux du **proposeur**, qui a été payé pour des tâches
dont la ligne ne porte aucun estimé :

| mesure (`runs[].summary[].proposer`) | replay baseline | replay knowledge | diagnostic baseline | diagnostic knowledge |
|---|---:|---:|---:|---:|
| `ticks` payés | 0 | 4 | 0 | **7** |
| `ticks_on_unreached` | 0 | 0 | 0 | **6** |
| `total_known_usd.proposer` (facturé dans les lignes) | 0 | 0,006829084 | 0 | 0,008538496 |
| `proposer.paid_usd` (lu dans `logs/optimizer_calls.jsonl`) | 0 | 0,006829084 | 0 | **0,062991276** |
| `proposer.unattributed_usd` (= payé − facturé) | 0 | 0 | 0 | **0,054452780** |

Sur le rejeu, payé = facturé : chaque tick a atterri sur une tâche atteinte, et la réconciliation
lignes ↔ ledger est exacte. Sur le run de diagnostic, 6 des 7 ticks sont tombés sur une tâche que le
flux n'a jamais atteinte, donc sur une ligne qui n'existe pas comme mesure : les dollars existent, la
ligne qui devrait les porter n'existe pas. C'est le cas que l'AC demande de distinguer, et il est
désormais un champ du manifeste, pas une note de bas de page.

### 5.3 Lignes ↔ ledger

| forme du même montant | valeur (tokens) | source |
|---|---:|---|
| Σ `optimizer_tokens` des lignes | 22763,613333 | `runs[replay].cells[code-memory-only].proposer_tokens.rows` |
| compteur cumulé du flux, **valeur finale** | 22763,613 | `…proposer_tokens.stream_final` |
| Σ `ledger.per_task.proposer_tokens` | 22763,612 | `…proposer_tokens.ledger_per_task_total` |
| `code_memory_state → opt_tokens` | 22763,613333 | `runs[replay].cells[code-memory-only].state.counters.opt_tokens` |

Les trois formes s'accordent à 0,001 token près : les compteurs du flux sont arrondis au millième,
les lignes ne le sont pas. **Aucune n'est sommée sur les autres** : `code_memory.proposer_tokens` est
un total courant, écrit à l'identique sur chaque ligne de la série ; l'additionner facturerait la
dépense de la première tâche une fois par tâche suivante (`experiments/scripts/aggregate.py:466`, et
le commentaire de `stream_snapshots`).

En dollars, la même égalité, sur deux sources indépendantes : `runs[replay].ledger.cost_usd` =
0,006829084 USD (Σ `logs/optimizer_calls.jsonl`) = index `sum_api_estimated_overhead_usd`.

### 5.4 Lignes ↔ export natif — la branche qui n'existait pas

Jusqu'à ce ticket, aucun chemin de code n'ouvrait un `vibe-export-*/export.json` : la réconciliation
était lignes ↔ compteur de flux, jamais lignes ↔ comptabilité de l'agent.
`experiments/scripts/native_export_check.py` la produit, en réutilisant `te_harness.vibe.export_usage`,
`tokeneconomizer.trace.vibe.usage` et `tokeneconomizer.api_pricing.estimate` — les trois fonctions
avec lesquelles la ligne a été écrite et tarifée. Il lit maintenant **chaque run** du manifeste
(`--root RÔLE=CHEMIN`, ou `--run`).

| mesure | `replay-20261206` | `vibe-full-20261206` | source |
|---|---:|---:|---|
| exports natifs lus et hachés | 57 | 27 | `runs[].lines[].attempts[].native_export` |
| journaux natifs **complets** | 56 / 57 | 27 / 27 | `native_export_check` → `journal_status` |
| Σ `row.json → api_cost_estimate.usd` | 0,956439904 | 0,409169412 | lignes, agent seul |
| Σ `export.json` (mappé puis tarifé) | **0,956439904** | **0,409169412** | exports, agent seul |
| Σ journaux natifs complets | 0,887609088 | 0,409169412 | sessions natives |
| lignes en désaccord | **0 / 42** | **0 / 42** | `native_export_check` → `verdicts` |

Par bras, la réconciliation est exacte au dernier chiffre :

* replay baseline — 29 exports, `row` = `export` = `journal` = **0,477627292** USD ;
* replay knowledge-only — 28 exports, `row` = `export` = **0,478812612** USD, `journal` =
  0,409981796 USD ;
* diagnostic baseline — 22 exports, `row` = `export` = `journal` = **0,356977348** USD ;
* diagnostic knowledge-only — 5 exports, les trois = **0,052192064** USD (22 lignes sans export :
  les tâches non atteintes).

L'écart de 0,068830816 USD sur knowledge-only du rejeu n'est pas une erreur : c'est l'export
`vibe-export-fs_r7ams` de `task-16`, **deuxième tentative**, `outcome: deadline`, 51 étapes. Son
journal est coupé en pleine session ; `usage()` rend alors `partial` et `api_pricing.estimate`
refuse de tarifer des compteurs incomplets. Le lecteur le nomme (`journal_status.partial = 1`) au
lieu de le compter comme zéro ou de l'inventer. La ligne, elle, s'accorde toujours avec ses exports :
le harnais avait tarifé l'export, pas le journal.

C'est la réconciliation la plus forte du dossier : trois enregistrements produits par trois
composants différents (le harnais, la CLI Vibe, la CLI Vibe encore) tombent sur le même montant à
9 décimales pour 41 des 42 lignes du rejeu, et la 42ᵉ est expliquée par un journal tronqué, pas par
un désaccord — et pour les 20 lignes du run de diagnostic qui portent un export (les 22 autres sont
les tâches non atteintes, qui n'en ont aucun).

### 5.5 Les Unreached Tasks

Le run de référence n'en a **aucune** : il ne peut pas montrer le traitement d'une tâche non
atteinte. Le run de diagnostic, lui, en porte **22** sur 42 lignes (4 baseline, 18 knowledge-only),
et le manifeste les publie comme telles :

| mesure (`runs[vibe-full-20261206]`) | baseline | knowledge-only |
|---|---:|---:|
| lignes | 21 | 21 |
| `n_reached` / `n_unreached` | 17 / 4 | 3 / 18 |
| `n_valid` | 17 | 3 |
| `valid_series_usd.agent` | 0,356977348 | 0,052192064 |
| `total_known_usd.proposer` (proposeur facturé) | 0 | 0,008538496 |
| `proposer.paid_usd` (payé, `logs/optimizer_calls.jsonl`) | 0 | **0,062991276** |
| `proposer.unattributed_usd` | 0 | **0,054452780** (86,4 %) |

Les 22 lignes correspondantes portent `reason: unreached` et `reason_text`, la phrase du run ; leur
`attempts[]` est vide. Aucune n'est comptée comme un échec (`resolved: false` sans tentative n'entre
ni dans le dénominateur de résolution ni dans la moyenne par tâche), et aucune ne prétend avoir
coûté : leur ligne n'a pas d'`api_cost_estimate`.

C'est là que la distinction mord, et le manifeste la porte champ par champ : **6 des 7 ticks** du
proposeur sont tombés sur une `run_dir` dont la ligne est `unreached` et ne porte donc aucun estimé.
Les dollars existent, la ligne qui devrait les porter n'existe pas, et la réconciliation lignes ↔
ledger échoue réellement — 0,054452780 USD sur 0,062991276 payés, soit 86,4 %. Le distinguer est ce
que demande l'AC ; le démontrer demande l'arbre qui les porte, et c'est maintenant celui que le
manifeste atteste comme `diagnostic`.

Ce que ce run ne dit pas : **pourquoi** rien n'a été admis. Son état sauvegardé porte 3 sessions de
digest et 0 fait, et son proposer a rendu 24 candidats sur 6 de ses 7 ticks ; mais le ledger par
tâche qui compterait les refus n'existe pas dans ce run-là, donc ce rapport ne convertit pas « 0 fait
admis » en « tout a été refusé ». Seule la cellule du 2026-12-07 (`experiments/README.md:497`) dit
cela, pour elle-même.

## 6. AC3 — le gate d'apprentissage n'a pas été atteint

### 6.1 Les mesures

| mesure | valeur | source |
|---|---|---|
| ticks du proposeur payés | 4 (`task-3`, `task-8`, `task-13`, `task-18`) | `runs[replay].ledger.ticks`, `ledger.replies[].instance` |
| coût du proposeur | 0,006829084 USD | `runs[replay].ledger.cost_usd` |
| forme des réponses | **1 empreinte distincte** pour 4 ticks, 31 caractères chacune (les quatre réponses sont la même) | `runs[replay].ledger.reply_summary.{distinct_digests,ticks,min_chars,max_chars}`, `ledger.replies[].reply_sha256` |
| candidats proposés | 0 | `runs[replay].ledger.reply_summary.candidates_total` |
| propositions soumises à l'admission | 0 | `runs[replay].cells[code-memory-only].ledger.per_task_totals.proposals` |
| propositions admises | 0 | `…per_task_totals.admitted` |
| refus | `{}` | `…per_task_totals.refusals` |
| faits admis dans l'état | 0 (`facts: {}`) | `runs[replay].cells[code-memory-only].state.counters.facts` |
| sessions retenues par le digest | 0 | `…state.counters.digest_sessions` |
| cartes livrées | 0 | `runs[replay].cells[].delivery.cards_injected` |
| caractères livrés | 0 | `…delivery.injected_chars` |
| appels de hook répondus | **388** | `runs[replay].cells[code-memory-only].delivery.after_tool_calls` |
| lignes avec le canal installé | 21 / 21 | `runs[replay].cells[].delivery.channel_installed` |
| racines d'attempt présentes | 0 / 28 | `replay_vibe_digest.py --manifest` → `measures.roots_missing` |

### 6.2 La phrase que ce rapport doit, et celle qu'il s'interdit

**Le gate n'a pas été atteint : rien n'a été soumis à l'admission, donc rien n'a été refusé ni
admis ; la livraison était active (388 appels de hook répondus) et n'a rien livré.**

Il ne faut **pas** écrire « l'admission a tout refusé ». `ledger.per_task.refusals` vaut `{}` : aucune
proposition ne lui a été présentée. La chaîne, sur le code de cette branche :

1. les 28 tentatives sont attestées, donc `CodeMemoryStage._fold_attempts` les replie une à une ;
2. chacune est absorbée par `CodeMemory.absorb` → `Digest.absorb(session_unit(...))`, et la preuve de
   chaque lecture se vérifie contre la racine de la tentative — **disparue** (§4) ;
3. le digest reste `{"sessions": []}`, donc le prompt du proposeur ne porte aucune observation
   citable ;
4. le proposeur, payé quatre fois, répond `{"extractors": [], "facts": []}` — 31 caractères, une
   seule empreinte (`reply_summary.distinct_digests: 1`) ;
5. `_apply_proposals` n'admet rien : `facts` reste `{}`, `proposals = admitted = 0` ;
6. `after_tool` n'a aucun Code Memory à sélectionner : 0 carte, 0 caractère, sur 21 / 21 tâches.

### 6.3 Le contre-contrôle, sans lequel on conclurait à tort

Le canal était **installé et vivant** : `knowledge_channel_installed: true` sur 21 / 21 lignes et
388 appels de hook effectivement répondus. Ce n'est donc pas « le gate n'est pas implémenté » mais
« le gate n'a pas été atteint ». C'est la distinction que fait `experiments/README.md` entre un cell
à 0 appel et un cell à 0 livraison.

Accessoirement, le proposeur a coûté 0,006829 USD **pour ne rien proposer** : un appel payé sur des
compteurs vides reste une dépense. C'est un fait de coût, pas un résultat de valeur. Le run de
diagnostic, lui, a payé 0,062991276 USD pour 24 candidats qui n'ont laissé aucun fait : deux formes
du même échec de valeur, à des prix différents.

### 6.4 Aucune conclusion de gain

Aucune n'est tirée, et aucune ne pourrait l'être :

* 0 carte livrée ⇒ rien du Code Memory n'a pu modifier le travail de l'agent ; l'écart de 1,68 %
  mesure un proposeur payé à vide, pas la valeur du Code Memory ;
* 21/21 résolutions dans les deux bras ⇒ aucun effet qualité à comparer ;
* le projet est mono-fichier et chaque tâche réécrit ce fichier : « 0 fait admis » y est le résultat
  attendu (`experiments/README.md:497`), donc un corpus négatif par construction, pas un échec.

## 7. AC4 — les traces brutes restent hors de git

| contrôle | résultat | où |
|---|---|---|
| fichiers suivis sous `.vibe-home` | 0 | `git ls-files`, filtré sur `.vibe-home` |
| artefact de run suivi (transcript, `vibe-export-*`, journal natif, log d'évaluateur) | 0 ; les quatre chemins suivis qui portent un de ces mots sont du code et des fixtures écrites à la main | `git ls-files`, filtré sur `transcript`, `vibe-export-`, `journal`, `evaluator` |
| `.jsonl` de run ré-inclus nommément dans `.gitignore` | 3 (le fixture des lignes du 6 décembre, les 2 flux de #113) | `.gitignore` |
| chemin absolu dans `manifest.json` | 0 (`/Users/`, `/home/`, `/private/` : absents) | `test_the_committed_manifest_holds_no_forbidden_run_data` |
| prompt, réponse de modèle, contenu de fichier dans `manifest.json` | 0 (aucune valeur de chaîne > 200 caractères) | idem |
| secrets | 0 : aucune clé d'API (`sk-` en tête de jeton : absent — les seules occurrences sont dans `task-N`), aucun `Bearer …`, aucun `MISTRAL_API_KEY=<valeur>` | idem |

Le manifeste ne contient que des références (chemin relatif + `sha256` + octets), les compteurs que
les lignes publient déjà, **la comptabilité des exports** que le `export.json` de la CLI est seul à
porter (`attempts[].native_export.{usage,cost_usd,steps,outcome,session_id}` : 57 blocs, aucune
ligne ne les porte), et les phrases que le run de diagnostic a écrites lui-même — sa note
`recorded_results.note` (196 caractères) et les deux arrêts de flux (168 et 128) — les seules
chaînes longues du document. Ce qui n'y est pas, délibérément : les
transcripts, les journaux natifs, les `stdout`/`stderr`, les `export.json` recopiés, le bloc
`config` Vibe (providers, alias, prix), les prompts et les réponses du proposeur, les identités de
machine. Le log du proposeur reste hors du dépôt ; le manifeste n'en garde que le nombre de ticks,
leurs coûts, le nombre de candidats et le `sha256` de chaque réponse.

La dérogation est celle que `docs/benchmark/refusals-113/README.md` a établie : la règle, plus des
exceptions nommées une par une, chacune avec sa raison et son retrait en une commande. Elle est
documentée dans `docs/benchmark/vibe-20261206/README.md`, et `CLAUDE.md` dit ce que le manifeste
ajoute à la règle : des tables dérivées (`verdicts`, `usage`, `cost`, `tokens`, le ledger du
proposeur), pas seulement un chemin, un `sha256` et un nombre d'octets.

## 8. AC5 — le rejeu du digest depuis le manifeste seul

`experiments/scripts/replay_vibe_digest.py` reçoit `--manifest` (et `--root` pour désigner le cell
quand le corpus est sur la machine, `--run` quand le document en atteste plusieurs). Il ne globbe
plus de répertoire, ne lit plus de `row.json` pour deviner la série, la cadence ou les tentatives :
le document les nomme. Le chemin `--series/--calls/--state` reste, inchangé, et les trois scripts
qui le pilotent n'ont pas bougé.

| mesure | `--series` (avant) | `--manifest --root <cell>` | `--manifest` seul |
|---|---:|---:|---:|
| tâches repliées | 21 | 21 | 0 (21 signalées ignorées) |
| tentatives passées à l'absorb | 28 | 28 | 28 |
| tentatives avec une observation | 0 | 0 | 0 |
| ticks répondus | 4 | 4 | 0 |
| candidats / admis / refus | 0 / 0 / `{}` | 0 / 0 / `{}` | 0 / 0 / `{}` |
| racines présentes | 0 / 28 | 0 / 28 | 0 / 28 |
| transcripts présents | 28 / 28 | 28 / 28 | **0 / 28**, signalé |
| réconciliation avec l'état sauvegardé | identique sur 4 champs | identique sur 4 champs | état absent, signalé |
| ce que le document **déclare** | — | 21 tâches, 28 tentatives attestées, 4 ticks payés, 0 candidat | idem |

Les deux premières colonnes sont **identiques mesure pour mesure** : le manifeste remplace la marche
de répertoire sans changer le repli qu'elle produisait. La troisième est ce que l'AC demande
vraiment, et le rapport dit exactement ce qu'elle vaut :

* **ce que le manifeste seul achète** : il nomme les 21 tâches de la cellule dans l'ordre du flux, les
  28 tentatives attestées avec leur transcript et leur racine, la série, la cadence, le fichier de
  réponses, les 4 ticks payés avec leur coût et leurs candidats, le chemin de l'état à réconcilier, et
  les deux bases de coût de chaque cellule. C'est `provenance.declared` dans `replay.json`, et c'est
  tout ce dont un rapport a besoin pour citer une figure sans le corpus ;
* **ce qu'il n'achète pas** : les octets des traces et le texte des réponses. AC4 les garde hors de
  git, donc sans `--root` le repli est de 0 tâche, chaque cycle ignoré dit *quelle* trace lui manque
  (« no transcript on disk under … »), les compteurs `transcripts_missing` et
  `reconciliation_absent` le disent, et le script imprime la ligne qui sépare les deux. Rien n'est
  ignoré en silence.

### Ce que l'AC 5 ne prouve pas

Le chargement, oui ; l'admission, non. Sur ce corpus **0 des 28 racines n'existe plus**, donc aucune
preuve ne peut être re-vérifiée et le digest reste vide : `replay_vibe_digest.py` le dit lui-même —
« *this corpus cannot replay admission* ». Ce n'est pas un défaut du manifeste ni du rejeu, c'est un
défaut du run : `TE_KEEP_WORKSPACES=1` aurait gardé les arbres. Tant qu'un run ne le fait pas, aucun
rejeu ne peut décider quoi que ce soit de l'admission, et ce rapport ne le prétend pas.

## 9. Les figures du ticket — correction de provenance, pour mémoire

Le ticket #129 cite deux nombres. Aucun des deux ne décrit ce corpus. Ce rapport ne les conteste pas
— aucun critère ne l'y autorise — : il consigne ce que les artefacts versionnés portent, pour la
trace.

| figure du ticket | ce que portent les artefacts | source |
|---|---|---|
| **0,713719 USD** | le run de référence coûte **0,963268988 USD** (0,477627292 + 0,485641696) ; `grep -ral "713719"` ne rend rien dans l'un ou l'autre arbre | `runs[replay-20261206].summary[]` ; `§11` |
| **« 16 propositions »** | **0 candidat** sur le run de référence ; **24** sur le run de diagnostic (4 sur chacun de ses 6 ticks utiles — le premier, tronqué à 4 000 caractères par le harnais d'alors, n'en a rendu aucun) ; **16** est le nombre de candidats que la cellule `knowledge-only` du 2026-12-07 a soumis et tous fait refuser | `runs[].ledger.reply_summary.candidates_total` ; `experiments/README.md:497` |

## 10. Ce que ce rapport ne conclut pas

* **Aucun gain.** Ni en tokens, ni en dollars, ni en qualité. 0 carte livrée ne peut pas produire de
  gain, et 21/21 résolutions dans les deux bras ne laisse aucune marge à mesurer.
* **Aucune valeur du Code Memory en général.** `calculator` est un projet mono-fichier, ces runs sont
  des runs de fumée, et « 0 fait admis » y est attendu (#136).
* **Aucune preuve que l'admission fonctionne.** Elle n'a jamais été atteinte sur le rejeu ; sur le
  run de diagnostic, 24 candidats n'ont laissé aucun fait et le ledger qui compterait les refus
  n'existe pas dans ce run-là (§5.5).
* **Aucune preuve de reproductibilité des runs.** L'arbre du rejeu est celui de `c5c2e01` (empreinte
  recalculée), mais l'état du worktree du run de diagnostic (`19bdce92…` contre `6cb45658…` pour
  `998fa8b`) n'est pas récupérable. Aucun corpus ne peut être rejoué à l'identique depuis ce dépôt.
* **Aucune généralisation des deux bases de coût.** Elles coïncident sur les dollars de l'agent des
  deux runs parce que rien n'a été relancé ; elles ne divergent ici que sur la dépense proposeur du
  run de diagnostic, et le cas synthétique
  (`test_vibe_row_reconciliation.py::test_the_summary_keeps_valid_series_dollars_apart_from_total_known_spend`)
  reste le seul endroit où une relance et une mesure incomplète sont produites de toutes pièces.

## 11. Reproduire

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
R=~/Documents/TokenEconomizer/experiments/results
REPLAY=$R/replay-20261206/vibe_webbench_deepseekv41flash1017
FULL=$R/vibe-full-20261206/vibe_webbench_deepseekv41flash1017

# 1. le manifeste, identique octet pour octet
"$P" experiments/scripts/manifest_vibe_corpus.py \
  --run replay-20261206    "$REPLAY" reference \
  --run vibe-full-20261206 "$FULL"   diagnostic \
  --out /tmp/manifest.json
cmp /tmp/manifest.json docs/benchmark/vibe-20261206/manifest.json

# 2. les dollars, les deux bases et l'attribution du proposeur
"$P" experiments/scripts/aggregate.py "$REPLAY" --out /tmp/index-129
#    -> /tmp/index-129/summary_by_cell.csv
"$P" experiments/scripts/aggregate.py "$FULL" --out /tmp/index-full

# 3. la réconciliation avec les exports natifs, sur les deux runs
"$P" experiments/scripts/native_export_check.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json \
  --root replay-20261206="$REPLAY" --root vibe-full-20261206="$FULL"

# 4. le rejeu du digest depuis le manifeste (seul, puis avec le corpus)
"$P" experiments/scripts/replay_vibe_digest.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --out /tmp/replay-alone
"$P" experiments/scripts/replay_vibe_digest.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --root "$REPLAY" --out /tmp/replay-129

# 5. l'empreinte du worktree de chaque run, recalculée depuis son commit enregistré
#    (même recette que experiments/te_harness/vibe.py:source_identity, sur l'arbre commité)
for SHA in c5c2e01f11234843e71e331b4b0b4509cece7695 \
           998fa8b625ed35932c716caf54551bcb4038fce4 ; do
  rm -rf /tmp/tree && mkdir /tmp/tree
  git archive "$SHA" | tar -x -C /tmp/tree
  "$P" - "$SHA" <<'EOF'
import hashlib, os, subprocess, sys
sha = sys.argv[1]
names = subprocess.run(["git", "ls-tree", "-r", "--name-only", sha],
                       capture_output=True, text=True, check=True).stdout.split("\n")
digest = hashlib.sha256()
for name in sorted(n for n in names if n):
    path = os.path.join("/tmp/tree", name)
    digest.update(name.encode() + b"\0")
    digest.update(hashlib.sha256(open(path, "rb").read()).digest()
                  if os.path.isfile(path) else b"missing")
print(sha[:7], digest.hexdigest())
EOF
done
#    -> c5c2e01 8563a628… (= l'empreinte du rejeu) ; 998fa8b 6cb45658… (≠ 19bdce92…)

# 6. les garde-fous, hors ligne, sans le corpus
"$P" -m pytest experiments/tests/test_vibe_corpus_manifest.py \
   experiments/tests/test_replay_vibe_digest.py -q
```

## Provenance

- Dépôt : `maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization`.
- Run de référence : `experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017/`
  (gitignoré, 220 Mo) ; 42 `row.json`, 57 exports natifs, 2 fichiers de flux, 4 ticks de proposeur.
- Run de diagnostic : `experiments/results/vibe-full-20261206/vibe_webbench_deepseekv41flash1017/`
  (gitignoré, 90 Mo) ; 42 `row.json` dont 22 `unreached`, 27 exports natifs, 7 ticks de proposeur.
- Artefacts : `docs/benchmark/vibe-20261206/manifest.json` (schéma `vibe-corpus-manifest/2`),
  `experiments/scripts/manifest_vibe_corpus.py`, `experiments/scripts/native_export_check.py`,
  `experiments/scripts/replay_vibe_digest.py` (`--manifest`, `--run`),
  `experiments/tests/test_vibe_corpus_manifest.py`,
  `experiments/tests/test_replay_vibe_digest.py`.
- Tarif et modèle : `deepseek-v4-1-flash-1017`, Mistral Standard, 0,30 / 0,007 / 1,20 USD par Mtok,
  vérifié le 2026-12-06. Une estimation, pas une facture.
