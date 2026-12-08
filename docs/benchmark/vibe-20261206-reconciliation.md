# Réconciliation du corpus Vibe du 6 décembre 2026 — #129

Rejeu `replay-20261206`, projet `calculator`, seed 0, Vibe 3.2.1, `deepseek-v4-1-flash-1017`,
2 bras × 21 tâches. Base `integration/96-vibe-stabilization`. Chaque figure ci-dessous est tracée
soit à un champ de `docs/benchmark/vibe-20261206/manifest.json`, soit à une colonne de
`index/summary_by_cell.csv` produite par `experiments/scripts/aggregate.py`.

> **Corpus de diagnostic, explicitement non représentatif** (#136). `calculator` est un projet
> mono-fichier, et ce run est un run de fumée historique : il atteste que la chaîne
> Vibe → Web-Bench → Knowledge tourne et que ses compteurs se réconcilient. **Il ne mesure pas la
> valeur de Knowledge, et aucune figure de ce rapport ne doit être lue comme un gain.** Sur un
> projet dont l'unique source est le fichier que chaque tâche réécrit, « 0 fait admis » est le
> résultat attendu (`experiments/README.md:497`), pas un échec du run.

## 1. Le résultat en une phrase

Les trois enregistrements d'une tâche — sa ligne, le ledger de la série et l'export natif de
l'agent — disent **le même montant** : 0,477627 USD pour baseline, 0,478813 USD pour
knowledge-only, plus 0,006829 USD de proposeur, soit 0,963269 USD pour le run. Le gate
d'apprentissage, lui, **n'a pas été atteint** : le proposeur a été payé quatre fois pour répondre à
un digest vide, rien n'a été soumis à l'admission, et rien n'a été livré.

## 2. Quelle arborescence soutient quelle phrase

Deux arbres existent sur la machine de mesure et **ne disent pas la même chose**. Aucune phrase de ce
rapport ne les mélange.

| phrase | arbre | versionné ? |
|---|---|---|
| les dollars, les deux bases de coût, le gate, les exports natifs, le rejeu du digest | `replay-20261206/vibe_webbench_deepseekv41flash1017` | **oui**, via `manifest.json` |
| les 22 Unreached Tasks et les 86 % de dépense proposeur non facturée | `vibe-full-20261206/vibe_webbench_deepseekv41flash1017` | **non** — cité en contraste (§5.5), jamais dans le manifeste |

Conséquence à garder en tête : **ce corpus ne démontre pas** la distinction « Unreached Tasks »,
parce qu'il n'en a aucune (0 ligne `unreached`, 0 ligne `superseded`). Le §5.5 dit où la distinction
se démontre et à quel prix.

## 3. Ce que le run atteste de lui-même

| fait | valeur | source |
|---|---|---|
| modèle / provider / backend | `deepseek-v4-1-flash-1017` / `mistral` / `mistral` | `manifest.envelope.{model,provider,backend}` |
| version de l'agent | Vibe 3.2.1 | `manifest.envelope.vibe_version` |
| commit enregistré | `c5c2e01f11234843e71e331b4b0b4509cece7695` (`feat/92-vibe-bench-lane`) | `manifest.envelope.source_code.head` |
| empreinte du worktree | `8563a6285862a53c349e40be5936b48b47485959717ab8f3ba59303699c26aae` | `manifest.envelope.source_code.worktree_sha256` |
| révision Web-Bench | `7b31ca2b786eef120dd49ce63dd03d0c0006046d` | `manifest.envelope.webbench_revision` |
| tarif | 0,30 / 0,007 / 1,20 USD par Mtok (entrée / cache lu / sortie), vérifié le 2026-12-06 | `manifest.envelope.pricing`, `lines[].cost` |
| approbation | « Maintainer approved tier 1 of the #92 replay (42 task-runs, ~0.88 USD estimate) » | `manifest.envelope.approval` |

Deux réserves, et elles portent sur l'attestation elle-même :

* **L'empreinte du worktree n'est pas recalculable.** Le commit enregistré `c5c2e01` *est* un ancêtre
  de cette branche (75 commits en arrière), mais l'empreinte couvre aussi les fichiers non commités
  et non suivis présents sur le disque au moment du run (`experiments/te_harness/vibe.py:35`), et cet
  état a disparu. Mesuré : le digest de l'arbre de `c5c2e01` vaut `1507f768…`, pas le `8563a628…`
  enregistré — l'arbre du run portait donc au moins une différence non commitée. Le manifeste *cite*
  la valeur enregistrée ; il ne la prouve pas. Une attestation est une déclaration portant une empreinte, pas
  une preuve reproductible après coup.
* **Une estimation n'est pas une facture** (`tokeneconomizer/api_pricing.py:1-4`). Tous les dollars
  de ce rapport sont des estimations d'API de référence, jamais des montants facturés.

## 4. AC1 — chaque ligne et chaque tentative rattachée à sa trace native

`manifest.json` porte 42 lignes et **57 tentatives**, chacune avec le chemin relatif, le `sha256` et
le nombre d'octets de sa session native (le digest porte sur les `journal/*.jsonl` triés : nom, NUL,
octets) et le `sha256` de son `export.json`.

| mesure | valeur | source |
|---|---|---|
| lignes | 42 (21 baseline, 21 knowledge-only) | `manifest.lines[]` |
| tentatives listées | 57 (29 baseline, 28 knowledge-only) | `manifest.lines[].attempts[]` |
| tentatives liées à une trace native hachée | **57 / 57** | `attempts[].native_trace` non nul |
| tentatives pleinement vérifiables (`reason: null`) | **0 / 57** | `attempts[].reason` |
| `no-attempt-attestation` | 29 | idem |
| `root-released` | 28 | idem |
| `trace-absent` | 0 | idem |
| `unreached` | 0 | idem |
| attribution `recorded` / `mtime-order` | 21 / 36 | `attempts[].attribution` |
| racines attestées encore présentes | 0 / 28 | `attempts[].root.present` |

Ce que cela veut dire, sans arrondir :

* **Baseline (29 tentatives).** Le bras n'installe aucun canal Knowledge, donc le harnais n'atteste
  aucune identité de tentative : aucun des 21 `row.json` ne porte `knowledge_attempts`. Les exports
  existent et sont hachés, mais **quel export appartient à quelle tentative n'est pas enregistré** —
  seul l'ordre des mtime les sépare, et c'est pourquoi `attribution: mtime-order` et
  `reason: no-attempt-attestation` vont ensemble. C'est exactement le cas que la deuxième phrase de
  l'AC nomme : la tentative est listée, avec sa raison, plutôt que fondue dans un « missing ».
* **Knowledge-only (28 tentatives).** Les identifiants, transcripts et racines sont attestés
  (`row.json → knowledge_attempts`). La ligne nomme elle-même la session de sa dernière tentative
  (`knowledge_observed_transcript`), d'où `attribution: recorded` ; les tentatives précédentes
  d'une tâche à deux essais retombent sur l'ordre des mtime. Les 28 transcripts par tentative sont
  sur le disque ; **les 28 racines ne le sont plus** (`TE_KEEP_WORKSPACES` n'était pas armé), d'où
  `root-released` : la trace est là, les preuves qu'elle portait ne sont plus re-vérifiables.

Aucune ligne n'a été perdue pour rendre le compte rond : `attempts[]` est vide seulement là où rien
n'a jamais tourné, et `reason: unreached` est réservé à ce cas.

## 5. AC2 — lignes, ledger et export natif réconciliés

### 5.1 Les dollars, agent et proposeur séparés

| | baseline | knowledge-only | source |
|---|---:|---:|---|
| agent (estimation API) | 0,477627292 | 0,478812612 | `lines[].cost.agent_usd` ; index `sum_api_estimated_cost_usd` |
| proposeur | 0 | 0,006829084 | `lines[].cost.proposer_usd` ; index `sum_api_estimated_overhead_usd` |
| total | 0,477627292 | 0,485641696 | `lines[].cost.total_usd` ; index `sum_api_estimated_total_usd` |
| écart knowledge / baseline | — | **+0,008014404 USD (+1,68 %)** | calculé sur les deux lignes ci-dessus |
| **total du run** | | **0,963268988 USD** | somme des deux colonnes `total` |

Le chargeur proposeur ne peut pas se cacher dans la figure de l'agent : `agent_usd` et
`proposer_usd` sont deux colonnes distinctes du manifeste comme de l'index, et leur somme seule fait
`total_usd` (`experiments/tests/test_vibe_row_reconciliation.py:188-193`).

Les deux bras ont résolu **21/21** tâches ; le pass@1 diffère (13 baseline, 14 knowledge-only) mais
le pass@N non. Aucun arbitrage qualité/coût n'est donc possible ici, et aucun n'est tiré.

### 5.2 Valid Series et Total Known Spend

| colonne de l'index | baseline | knowledge-only |
|---|---:|---:|
| `n_valid` | 21 | 21 |
| `sum_api_estimated_cost_usd_valid` | 0,477627292 | 0,478812612 |
| `sum_api_estimated_total_usd_valid` | 0,477627292 | 0,485641696 |
| `n_trials_total_known` | 21 | 21 |
| `sum_api_estimated_cost_usd_total_known` | 0,477627292 | 0,478812612 |
| `sum_api_estimated_total_usd_total_known` | 0,477627292 | 0,485641696 |
| `n_total_known_incomplete` | 0 | 0 |

**Les deux bases coïncident sur ce corpus, et c'est une constatation, pas une démonstration.** Le
cell a 21 `row.json` pour 21 tâches comparées (`superseded = 0`), aucune tâche non atteinte
(`unreached = 0`) et aucune mesure incomplète (`n_total_known_incomplete = 0`) :
`experiments/scripts/aggregate.py --cell-state` le dit ligne par ligne
(`rows=21 compared=21 superseded=0 stream_lines=21 unreached=0 problems=0`).

Ce corpus **ne peut donc pas démontrer** qu'une Valid Series diffère d'un Total Known Spend. Ce qui
se démontre ici, c'est que les deux colonnes sont égales **parce que** rien n'a été relancé ni
interrompu — et le test synthétique
(`test_vibe_row_reconciliation.py::test_the_summary_keeps_valid_series_dollars_apart_from_total_known_spend`)
reste le seul endroit où l'écart est produit. Le §5.5 nomme l'arbre réel où il apparaît.

### 5.3 Lignes ↔ ledger

| forme du même montant | valeur (tokens) | source |
|---|---:|---|
| Σ `optimizer_tokens` des lignes | 22763,613333 | `cells[].proposer_tokens.rows` |
| compteur cumulé du flux, **valeur finale** | 22763,613 | `cells[].proposer_tokens.stream_final` |
| Σ `ledger.per_task.proposer_tokens` | 22763,612 | `cells[].proposer_tokens.ledger_per_task_total` |
| `knowledge_state → opt_tokens` | 22763,613333 | `cells[].state.counters.opt_tokens` |

Les trois formes s'accordent à 0,001 token près : les compteurs du flux sont arrondis au millième,
les lignes ne le sont pas. **Aucune n'est sommée sur les autres** : `knowledge.proposer_tokens` est
un total courant, écrit à l'identique sur chaque ligne de la série ; l'additionner facturerait la
dépense de la première tâche une fois par tâche suivante
(`experiments/scripts/aggregate.py:466`, et le commentaire de `stream_snapshots`).

En dollars, la même égalité, sur deux sources indépendantes :

| | valeur (USD) | source |
|---|---:|---|
| payé au proposeur | 0,006829084 | `manifest.ledger.cost_usd` (Σ `logs/optimizer_calls.jsonl`) |
| facturé dans l'index | 0,006829084 | index `sum_api_estimated_overhead_usd` |

### 5.4 Lignes ↔ export natif — la branche qui n'existait pas

Jusqu'à ce ticket, aucun chemin de code n'ouvrait un `vibe-export-*/export.json` : la réconciliation
était lignes ↔ compteur de flux, jamais lignes ↔ comptabilité de l'agent. `experiments/scripts/
native_export_check.py` la produit, en réutilisant `te_harness.vibe.export_usage`,
`tokeneconomizer.trace.vibe.usage` et `tokeneconomizer.api_pricing.estimate` — les trois fonctions
avec lesquelles la ligne a été écrite et tarifée.

| mesure | valeur | source |
|---|---:|---|
| exports natifs lus et hachés | 57 | `lines[].attempts[].native_export` |
| journaux natifs **complets** | 56 / 57 | `native_export_check` → `journal_status` |
| Σ `row.json → api_cost_estimate.usd` | 0,956439904 | lignes, agent seul |
| Σ `export.json` (mappé puis tarifé) | **0,956439904** | exports, agent seul |
| Σ journaux natifs complets | 0,887609088 | sessions natives |
| lignes en désaccord | **0 / 42** | `native_export_check` → `verdicts` |

Par bras, la réconciliation est exacte au dernier chiffre :

* baseline — 29 exports, `row` = `export` = `journal` = **0,477627292** USD ;
* knowledge-only — 28 exports, `row` = `export` = **0,478812612** USD, `journal` =
  0,409981796 USD.

L'écart de 0,068830816 USD sur knowledge-only n'est pas une erreur : c'est l'export
`vibe-export-fs_r7ams` de `task-16`, **deuxième tentative**, `outcome: deadline`, 51 étapes. Son
journal est coupé en pleine session ; `usage()` rend alors `partial` et `api_pricing.estimate`
refuse de tarifer des compteurs incomplets. Le lecteur le nomme (`journal_status.partial = 1`) au
lieu de le compter comme zéro ou de l'inventer. La ligne, elle, s'accorde toujours avec ses exports :
le harnais avait tarifé l'export, pas le journal.

C'est la réconciliation la plus forte du dossier : trois enregistrements produits par trois
composants différents (le harnais, la CLI Vibe, la CLI Vibe encore) tombent sur le même montant à
9 décimales pour 41 des 42 lignes, et la 42ᵉ est expliquée par un journal tronqué, pas par un
désaccord.

### 5.5 Les Unreached Tasks

**Zéro sur ce corpus**, dans les deux bras (`aggregate --cell-state` : `unreached=0`). Ce rapport ne
peut donc pas *montrer* le traitement des Unreached Tasks ; il peut seulement constater que le code
qui les traite existe et est épinglé (`aggregate.py:187`, `:589`, `:792`, et
`test_vibe_row_reconciliation.py:213-245`).

L'arbre qui les porte est `vibe-full-20261206`, **non versionné et non couvert par le manifeste** :
22 lignes `unreached` (4 baseline, 18 knowledge-only) sur 42, mesurées le 2026-12-06 avec le code de
cette branche :

| mesure sur `vibe-full-20261206` | baseline | knowledge-only |
|---|---:|---:|
| lignes | 21 | 21 |
| `n_reached` / `n_unreached` | 17 / 4 | 3 / 18 |
| `n_valid` | 17 | 3 |
| `sum_api_estimated_cost_usd` (agent) | 0,356977348 | 0,052192064 |
| `sum_api_estimated_overhead_usd` (proposeur facturé) | 0 | 0,008538496 |
| dépense proposeur **payée** (`logs/optimizer_calls.jsonl`) | — | **0,062991276** |
| **écart non attribué** | — | **0,054452780 (86,4 %)** |

C'est là que la distinction mord : 5 des 7 ticks du proposeur sont tombés sur des `run_dir` dont la
ligne est `unreached` et ne porte donc aucun `api_cost_estimate`. Les dollars existent, la ligne qui
devrait les porter n'existe pas, et **la réconciliation lignes ↔ ledger échoue réellement** — sur cet
arbre, pas sur celui du manifeste. Le distinguer est ce que demande l'AC ; le démontrer demande de
citer `vibe-full`, ce que ce rapport fait explicitement, sans le confondre avec le corpus attesté.

## 6. AC3 — le gate d'apprentissage n'a pas été atteint

### 6.1 Les mesures

| mesure | valeur | source |
|---|---:|---|
| ticks du proposeur payés | 4 (`task-3`, `task-8`, `task-13`, `task-18`) | `manifest.ledger.ticks`, `ledger.replies[].instance` |
| coût du proposeur | 0,006829084 USD | `manifest.ledger.cost_usd` |
| longueur de chaque réponse | 31 caractères, 4 empreintes distinctes | `ledger.replies[].response_chars`, `reply_sha256` |
| candidats proposés | 0 | `ledger.candidates_by_task` |
| propositions soumises à l'admission | 0 | `cells[].ledger.per_task_totals.proposals` |
| propositions admises | 0 | `cells[].ledger.per_task_totals.admitted` |
| refus | `{}` | `cells[].ledger.per_task_totals.refusals` |
| faits admis dans l'état | 0 (`facts: {}`) | `cells[].state.counters.facts` |
| sessions retenues par le digest | 0 | `cells[].state.counters.digest_sessions` |
| cartes livrées | 0 | `cells[].delivery.cards_injected` |
| caractères livrés | 0 | `cells[].delivery.injected_chars` |
| appels de hook répondus | **388** | `cells[].delivery.after_tool_calls` |
| lignes avec le canal installé | 21 / 21 | `cells[].delivery.channel_installed` |
| racines d'attempt présentes | 0 / 28 | `replay_vibe_digest.py --manifest` → `measures.roots_missing` |

### 6.2 La phrase que ce rapport doit, et celle qu'il s'interdit

**Le gate n'a pas été atteint : rien n'a été soumis à l'admission, donc rien n'a été refusé ni
admis ; la livraison était active (388 appels de hook répondus) et n'a rien livré.**

Il ne faut **pas** écrire « l'admission a tout refusé ». `ledger.per_task.refusals` vaut `{}` : aucune
proposition ne lui a été présentée. La chaîne, sur le code de cette branche :

1. les 28 tentatives sont attestées, donc `KnowledgeStage._fold_attempts` les replie une à une ;
2. chacune est absorbée par `Knowledge.absorb` → `Digest.absorb(session_unit(...))`, et la preuve de
   chaque lecture se vérifie contre la racine de la tentative — **disparue** (§4) ;
3. le digest reste `{"sessions": []}`, donc le prompt du proposeur ne porte aucune observation
   citable ;
4. le proposeur, payé quatre fois, répond `{"extractors": [], "facts": []}` — 31 caractères ;
5. `_apply_proposals` n'admet rien : `facts` reste `{}`, `proposals = admitted = 0` ;
6. `after_tool` n'a aucune Knowledge à sélectionner : 0 carte, 0 caractère, sur 21 / 21 tâches.

### 6.3 Le contre-contrôle, sans lequel on conclurait à tort

Le canal était **installé et vivant** : `knowledge_channel_installed: true` sur 21 / 21 lignes et
388 appels de hook effectivement répondus. Ce n'est donc pas « le gate n'est pas implémenté » mais
« le gate n'a pas été atteint ». C'est la distinction que fait `experiments/README.md` entre un cell
à 0 appel et un cell à 0 livraison.

Accessoirement, le proposeur a coûté 0,006829 USD **pour ne rien proposer** : un appel payé sur des
compteurs vides reste une dépense. C'est un fait de coût, pas un résultat de valeur.

### 6.4 Aucune conclusion de gain

Aucune n'est tirée, et aucune ne pourrait l'être :

* 0 carte livrée ⇒ rien de Knowledge n'a pu modifier le travail de l'agent ; l'écart de 1,68 %
  mesure un proposeur payé à vide, pas la valeur de Knowledge ;
* 21/21 résolutions dans les deux bras ⇒ aucun effet qualité à comparer ;
* le projet est mono-fichier et chaque tâche réécrit ce fichier : « 0 fait admis » y est le résultat
  attendu (`experiments/README.md:497`), donc un corpus négatif par construction, pas un échec.

## 7. AC4 — les traces brutes restent hors de git

| contrôle | résultat |
|---|---|
| fichiers suivis sous `.vibe-home` | 0 |
| transcript, `vibe-export-*`, journal natif, log d'évaluateur, capture | 0 fichier suivi |
| `.jsonl` de run ré-inclus nommément dans `.gitignore` | 3 (le fixture des lignes du 6 décembre, les 2 flux de #113) |
| chemin absolu dans `manifest.json` | 0 (`/Users/`, `/home/`, `/private/` : absents) |
| prompt, réponse de modèle, contenu de fichier dans `manifest.json` | 0 (aucune valeur de chaîne > 160 caractères) |
| secrets | 0 (`sk-…`, `Bearer …`, `MISTRAL_API_KEY=<valeur>` : absents) |

Le manifeste ne contient que des références (chemin relatif + `sha256` + octets) et des compteurs
déjà publiés par les lignes. Ce qui n'y est pas, délibérément : les transcripts, les journaux natifs,
les `stdout`/`stderr`, les `export.json` recopiés, le bloc `config` Vibe (providers, alias, prix), les
prompts et les réponses du proposeur, les identités de machine. Le log du proposeur reste hors du
dépôt ; le manifeste n'en garde que le nombre de ticks, leurs coûts, le nombre de candidats et le
`sha256` de chaque réponse.

La dérogation est celle que `docs/benchmark/refusals-113/README.md` a établie : la règle, plus des
exceptions nommées une par une, chacune avec sa raison et son retrait en une commande. Elle est
documentée dans `docs/benchmark/vibe-20261206/README.md`, et `CLAUDE.md` a été corrigé pour dire la
vérité sur ce que `.gitignore` ré-inclut.

## 8. AC5 — le rejeu du digest depuis le manifeste seul

`experiments/scripts/replay_vibe_digest.py` reçoit `--manifest` (et `--root` pour désigner le cell
quand le corpus est sur la machine). Il ne globbe plus de répertoire, ne lit plus de `row.json` pour
deviner la série, la cadence ou les tentatives : le document les nomme. Le chemin `--series/--calls/
--state` reste, inchangé, et les trois scripts qui le pilotent n'ont pas bougé.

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

Les deux premières colonnes sont **identiques mesure pour mesure** : le manifeste remplace la
marche de répertoire sans changer le repli qu'elle produisait. La troisième est ce que l'AC demande
vraiment — charger **à partir du manifeste seul** — et elle est honnête : sans corpus, le rejeu
annonce 0/28 racines et 0/28 transcripts, marque les 21 tâches comme non repliées, et n'invente ni
tick ni observation.

### Ce que AC5 ne prouve pas

Le chargement, oui ; l'admission, non. Sur ce corpus **0 des 28 racines n'existe plus**, donc aucune
preuve ne peut être re-vérifiée et le digest reste vide : `replay_vibe_digest.py` le dit lui-même —
« *this corpus cannot replay admission* ». Ce n'est pas un défaut du manifeste ni du rejeu, c'est un
défaut du run : `TE_KEEP_WORKSPACES=1` aurait gardé les arbres. Tant qu'un run ne le fait pas, aucun
rejeu ne peut décider quoi que ce soit de l'admission, et ce rapport ne le prétend pas.

## 9. Les figures du ticket qui ne se reproduisent pas

Le ticket #129 cite deux nombres. Aucun des deux ne décrit ce corpus, et ce rapport ne les reprend
pas — mais il ne réécrit pas non plus l'histoire : il publie ce qui se reproduit et dit ce qui ne se
reproduit pas.

| figure du ticket | ce qu'on mesure | explication |
|---|---|---|
| **0,713719 USD** | le run coûte **0,963268988 USD** (0,477627292 baseline + 0,485641696 knowledge-only) | `grep -ra "713719" experiments/results/` ne rend rien, sur aucun des deux arbres. La figure n'existe dans aucun artefact. |
| **« 16 propositions »** | **0 candidat** proposé sur `replay-20261206` ; **28** candidats sur `vibe-full-20261206` | 16 est le nombre de candidats **refusés par la cellule du 2026-12-07** (`experiments/README.md:497`), un autre run, avec un digest non vide et 28 refus. Ce n'est ni la demande (4 ticks × 4 candidats max = 16 slots) ni une proposition de ce corpus. |

Le désaccord n'est pas cosmétique : 0,713719 décrirait un run 26 % moins cher que celui qui a eu
lieu, et « 16 propositions » décrirait le mode d'échec de l'autre arbre (admission atteinte, tout
refusé) là où celui-ci n'a jamais atteint l'admission.

## 10. Ce que ce rapport ne conclut pas

* **Aucun gain.** Ni en tokens, ni en dollars, ni en qualité. 0 carte livrée ne peut pas produire de
  gain, et 21/21 résolutions dans les deux bras ne laisse aucune marge à mesurer.
* **Aucune valeur de Knowledge en général.** `calculator` est un projet mono-fichier, ce run est un
  run de fumée, et « 0 fait admis » y est attendu (#136).
* **Aucune preuve que l'admission fonctionne.** Elle n'a jamais été atteinte ici ; l'arbre où elle
  l'a été (`vibe-full-20261206`) a tout refusé et n'est pas attesté par le manifeste.
* **Aucune preuve de reproductibilité du run.** L'arbre du run différait de `c5c2e01` (digest
  `1507f768…` contre le `8563a628…` enregistré) et cet état n'est pas récupérable : l'empreinte
  n'est pas recalculable, et aucun corpus ne peut être rejoué à l'identique depuis ce dépôt.
* **Aucune généralisation des deux bases de coût.** Elles coïncident ici parce que rien n'a été
  relancé ; l'écart n'est démontré que par un cas synthétique et, en vrai, par `vibe-full`.

## 11. Reproduire

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
C=~/Documents/TokenEconomizer/experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017

# 1. le manifeste, identique octet pour octet
"$P" experiments/scripts/manifest_vibe_corpus.py --tree "$C" --out /tmp/manifest.json
cmp /tmp/manifest.json docs/benchmark/vibe-20261206/manifest.json

# 2. les dollars et les deux bases de coût
"$P" experiments/scripts/aggregate.py "$C" --out /tmp/index-129
#    -> /tmp/index-129/summary_by_cell.csv

# 3. la réconciliation avec les exports natifs
"$P" experiments/scripts/native_export_check.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --root "$C"

# 4. le rejeu du digest depuis le manifeste
"$P" experiments/scripts/replay_vibe_digest.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --root "$C" --out /tmp/replay-129

# 5. les garde-fous, hors ligne, sans le corpus
"$P" -m pytest experiments/tests/test_vibe_corpus_manifest.py \
   experiments/tests/test_replay_vibe_digest.py -q
```

## Provenance

- Dépôt : `maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization`.
- Corpus attesté : `experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017/`
  (gitignoré, 220 Mo) ; 42 `row.json`, 57 exports natifs, 2 fichiers de flux, 4 ticks de proposeur.
- Corpus cité en contraste, non attesté : `experiments/results/vibe-full-20261206/`
  (gitignoré) ; 42 `row.json` dont 22 `unreached`.
- Artefacts : `docs/benchmark/vibe-20261206/manifest.json` (schéma `vibe-corpus-manifest/1`),
  `experiments/scripts/manifest_vibe_corpus.py`, `experiments/scripts/native_export_check.py`,
  `experiments/scripts/replay_vibe_digest.py` (`--manifest`),
  `experiments/tests/test_vibe_corpus_manifest.py`.
- Tarif et modèle : `deepseek-v4-1-flash-1017`, Mistral Standard, 0,30 / 0,007 / 1,20 USD par Mtok,
  vérifié le 2026-12-06. Une estimation, pas une facture.
