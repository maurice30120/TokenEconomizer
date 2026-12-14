# Manifeste de provenance — rejeu Vibe du 6 décembre 2026 (#129)

`manifest.json` atteste **deux runs** du 6 décembre 2026 — `replay-20261206`, le rejeu dont le
rapport cite les chiffres, et `vibe-full-20261206`, le run d'origine dont les flux se sont arrêtés
tôt. Dans chaque run, il rattache chaque ligne — les 42 `row.json` des deux bras, **baseline
comprise** — et chacune de ses tentatives à la trace native dont elle vient : un chemin relatif, un
`sha256` et un nombre d'octets. C'est le document que le rapport de réconciliation
(`docs/benchmark/vibe-20261206-reconciliation.md`) cite champ par champ, et celui dont
`experiments/scripts/replay_vibe_digest.py --manifest` recharge le corpus.

> **Corpus de diagnostic, explicitement non représentatif** (#136). Les deux runs sont des runs de
> fumée historiques sur `calculator`, un projet mono-fichier : ils attestent que la chaîne
> Vibe → Web-Bench → Code Memory tourne et que ses compteurs se réconcilient. Aucun ne mesure la
> valeur du Code Memory et aucune de leurs figures ne s'y prête.

## Pourquoi ce fichier est dans le dépôt

`CLAUDE.md` interdit de committer des sorties de run (« transcripts, rows, streams, figures
rendered from runs and tables derived from them stay out of git »). Ce fichier n'est pas une
sortie de run : il ne contient **aucun contenu de run** — ni transcript, ni prompt, ni réponse de
modèle, ni `export.json` recopié, ni bloc `config` Vibe.

Ce qu'il contient, dit sans arrondir :

* des **références** vérifiables : chemin relatif, `sha256`, nombre d'octets ;
* les **compteurs que `row.json` publie déjà** — `verdicts`, `usage`, `cost` (agent et proposeur
  séparés), `tokens` — et les deux bases de coût de l'index (`valid_series_usd`,
  `total_known_usd`), cellule par cellule ;
* le **ledger du proposeur** : nombre de ticks payés, coût, candidats, `sha256` de chaque réponse —
  jamais la réponse ;
* et, pour chaque tentative, un bloc `native_export` qui **n'est publié par aucune ligne** :
  `usage` (4 compteurs), `cost_usd`, `steps`, `outcome`, `session_id`. C'est la comptabilité propre
  de l'agent, que le `export.json` de la CLI Vibe est seul à porter ; 57 blocs, 456 valeurs, et le
  pendant manquant de la réconciliation lignes ↔ export (§5.4 du rapport). Le README du manifeste
  le dit plutôt que de laisser croire que tout ici sort d'une ligne.

**Il duplique donc quatre champs par ligne** — `verdicts`, `usage`, `cost`, `tokens` — que
`experiments/tests/fixtures/vibe-20261206-rows.jsonl` porte déjà sous forme de contenu. C'est
délibéré : une ligne du manifeste est l'unité qu'un lecteur cite, et elle doit être attribuable à
un run et à une trace **sans** le fixture, qui a été enregistré à `3068d6e` (hors de la lignée de
cette branche). La copie reste honnête parce qu'elle est vérifiée : la somme des `cost` du run de
référence doit rendre les mêmes dollars publiés que le fixture épingle
(`test_vibe_corpus_manifest.py` importe `0.477627`/`0.478813`/`0.006829`/`0.485642` de
`test_vibe_row_reconciliation.py`, il ne les recopie pas).

Il est isolé sous `docs/benchmark/vibe-20261206/`, **ne remplace aucune figure du papier** et
n'alimente ni `README.md` ni `docs/assets/`. Ce qu'il porte en plus du fixture — le rattachement
aux traces, la comptabilité des exports, les deux runs, les deux bases de coût et le ledger du
proposeur — le fixture ne l'a pas.

Pour revenir à la règle : supprimer ce dossier suffit. Rien du produit ne le lit ; seuls
`experiments/tests/test_vibe_corpus_manifest.py`, `test_replay_vibe_digest.py` et les deux scripts
de `experiments/scripts/` l'ouvrent, et ils échouent franchement plutôt que de passer à vide.

## Inventaire

| fichier | quoi |
|---|---|
| `manifest.json` | le manifeste, `schema: vibe-corpus-manifest/2` : l'arbitrage du corpus, puis `runs[]` — deux runs, chacun avec son `envelope`, son `ledger` de proposeur, ses `cells[]`, son `summary[]` et ses `lines[42]`. |
| `README.md` | ce fichier : pourquoi il est là, comment le régénérer, comment le lire |

## Régénérer

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
R=~/Documents/TokenEconomizer/experiments/results
"$P" experiments/scripts/manifest_vibe_corpus.py \
  --run replay-20261206    "$R/replay-20261206/vibe_webbench_deepseekv41flash1017"    reference \
  --run vibe-full-20261206 "$R/vibe-full-20261206/vibe_webbench_deepseekv41flash1017" diagnostic \
  --out docs/benchmark/vibe-20261206/manifest.json
```

`experiments/scripts/manifest_vibe_corpus.py` est le **seul** écrivain du schéma. Il est hors ligne :
aucun modèle, aucun réseau, aucune horloge — le manifeste versionné doit rester identique octet pour
octet à une régénération des mêmes arbres, donc aucun champ ne bouge entre deux exécutions :

```bash
"$P" experiments/scripts/manifest_vibe_corpus.py --run replay-20261206 "$R/replay-20261206/vibe_webbench_deepseekv41flash1017" reference \
  --run vibe-full-20261206 "$R/vibe-full-20261206/vibe_webbench_deepseekv41flash1017" diagnostic \
  --out /tmp/m.json
cmp /tmp/m.json docs/benchmark/vibe-20261206/manifest.json    # silencieux = identique
```

`--run ID ARBRE RÔLE` se répète. Les deux rôles sont le vocabulaire du schéma, et un troisième est
refusé plutôt qu'inventé :

| `role` | ce qu'il dit du run |
|---|---|
| `reference` | le run dont un rapport cite les figures |
| `diagnostic` | le run attesté pour ce que lui seul montre (un flux arrêté, de la dépense qui n'a atterri sur aucune ligne), jamais mélangé aux figures d'un run de référence |

## Comment le lire

* `schema` — la version du document ; un lecteur refuse ce qu'il ne connaît pas.
* `generator` — le script et la raison de l'absence d'horodatage.
* `corpus` — l'arbitrage, valable pour la campagne entière : run de fumée historique,
  `representative: false`, mono-fichier, explicitement non représentatif de la valeur du Code Memory
  (#136). Il voyage avec l'artefact pour qu'un lecteur qui n'ouvre que le manifeste l'apprenne aussi.
* `runs[]` — un run par arborescence de résultats : `id`, `role`, `cell` (le nom du répertoire de la
  cellule, sous l'enveloppe), `envelope`, `ledger`, `cells[]`, `summary[]`, `lines[]`. Deux runs
  dans un même document vivent dans **deux répertoires** : leur `root` ne se confond jamais.
* `runs[].envelope` — ce que le run a dit de lui-même (`run_manifest.json`) : modèle, provider,
  version de Vibe, `source_code.{head, worktree_sha256}`, révision Web-Bench, campagne, tarif,
  `status`, et `recorded_results` (le résumé **écrit à côté du run** — ce n'est pas la source de
  vérité des figures, qui viennent des lignes via `experiments/scripts/aggregate.py`).
* `runs[].cells[]` — une entrée par (bras, projet, seed) : `series`, `code_memory_config`,
  `stream_stop` (la phrase du run sur l'arrêt de ce bras, ou `null`), `state` (chemin, `sha256`,
  compteurs lus), `stream` (chemin, `sha256`, lignes), `ledger` (`per_task_totals` sommé,
  `cumulative_final` lu en **valeur finale**), `delivery`, et `proposer_tokens` sous ses trois formes.
* `runs[].summary[]` — les deux bases de coût et l'attribution du proposeur, une entrée par cellule :
  `n_tasks`, `n_reached`, `n_unreached`, `n_valid`, `n_trials_total_known`,
  `n_total_known_incomplete`, `valid_series_usd`, `total_known_usd`, et
  `proposer.{ticks, ticks_on_unreached, paid_usd, unattributed_usd}`. `paid_usd` vient du ledger,
  `total_known_usd.proposer` des lignes : leur écart est de la dépense qu'aucune série valide ne peut
  absorber.
* `runs[].ledger` — les ticks payés du proposeur : nombre, coût, `by_task`, candidats par tâche,
  `sha256` de chaque réponse, et `reply_summary` (nombre de ticks, nombre d'**empreintes
  distinctes**, longueur min/max, total de candidats). **Jamais la réponse elle-même**, ni le prompt.
* `runs[].lines[]` — une entrée par `row.json`, triée par `source_path` : `verdicts`, `usage`,
  `cost` (`agent_usd`, `proposer_usd`, `total_usd` — les deux ne se mélangent jamais), `tokens` (les
  trois colonnes d'effective tokens de l'index), le transcript concaténé en référence, `attempts[]`,
  `reason`, `reason_text`, et `native_trace` / `native_export` de la dernière tentative.
* `runs[].lines[].attempts[]` — `id`, `index`, `attested`, `attribution` (`recorded` quand la ligne
  nomme elle-même la session, `mtime-order` quand seul l'ordre des exports la sépare), `native_trace`,
  `native_export`, `transcript`, `root`, et `reason`.

### Les quatre raisons, et ce que `null` veut dire

Une tentative non rattachable est listée avec **une** raison ; elles ne se confondent jamais :

| `reason` | ce qu'elle dit |
|---|---|
| `unreached` | le flux Web-Bench s'est arrêté plus tôt : rien n'a jamais tourné |
| `no-attempt-attestation` | le bras n'atteste aucune identité de tentative (baseline) : seule la trace existe, l'ordre des exports est une déduction par mtime |
| `root-released` | la tentative est attestée et sa trace est là, mais son Benchmark Workspace a été libéré : ses preuves ne sont plus re-vérifiables |
| `trace-absent` | la tentative est attestée et nommée, mais aucune session native n'existe |

`reason: null` est la seule valeur qui dise « attestée, tracée **et** vérifiable ». Sur ces deux runs
il n'y en a aucune :

| run | tentatives | `root-released` | `no-attempt-attestation` | `trace-absent` | `unreached` |
|---|---:|---:|---:|---:|---:|
| `replay-20261206` | 57 | 28 | 29 | 0 | 0 |
| `vibe-full-20261206` | 27 | 0 | 27 | 0 | 0 |

Une **ligne** peut aussi être `unreached` : le run de diagnostic en compte 22 (4 baseline, 18
code-memory-only), et chacune porte `reason: unreached` et le `reason_text` que le run a écrit
lui-même dans `run_manifest.json → results.stream_stop_details.<bras>` — « *Stopped after task-16
failed both attempts; …* » pour la baseline, « *Stopped after task-2 failed both attempts. …* »
pour code-memory-only. Le manifeste ne paraphrase pas cette phrase, il la recopie.

## Ce que le manifeste ne contient pas

Aucun prompt, aucune réponse de modèle, aucun transcript, aucun journal natif, aucun `export.json`
recopié, aucun `config` Vibe, aucun chemin absolu, aucune identité de machine, aucun secret. Aucune
chaîne n'y dépasse 200 caractères : les plus longues sont les phrases que les runs ont écrites
eux-mêmes — la note du run de diagnostic (196 caractères) et les deux phrases d'arrêt de flux
(168 et 128), que le lecteur a le droit d'avoir telles quelles.

Les champs `*.path` sont relatifs à la cellule du run ; le log du proposeur, lui, vit dans
l'enveloppe, d'où son `../logs/optimizer_calls.jsonl`. Les champs `*.rel` sont relatifs à ce que le
lecteur tient **déjà**, et c'est vrai de **tous**, `root` compris :

* pour une tentative (transcript, export, session native, **workspace**) : le répertoire de la
  tentative, celui que `source_path` nomme. `root.rel` vaut donc `ws-attempt1`, pas
  `code-memory-only/calculator_s0/<…>/ws-attempt1` ;
* pour une cellule (`state`, `stream`) : la cellule ;
* pour le log du proposeur : l'enveloppe.

`root.outside_tree` dit le seul cas où aucun chemin relatif ne peut nommer le workspace : il est
hors de la cellule (un `rel` qui remonte est alors `../…`, et la preuve n'est plus attestable).

## Le vérifier

Le rejeu vérifie l'empreinte SHA-256 et la taille des transcripts, du log du proposeur et de
l'état sauvegardé avant de les utiliser. Un fichier présent mais modifié provoque une erreur
d'intégrité ; un fichier absent reste signalé comme tel. La réconciliation vérifie aussi
l'empreinte des journaux natifs, noms de fichiers compris, même si leurs compteurs n'ont pas changé.

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
R=~/Documents/TokenEconomizer/experiments/results
"$P" -m pytest experiments/tests/test_vibe_corpus_manifest.py -q
# réconciliation contre les exports natifs, si les corpus sont sur cette machine
"$P" experiments/scripts/native_export_check.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json \
  --root replay-20261206="$R/replay-20261206/vibe_webbench_deepseekv41flash1017" \
  --root vibe-full-20261206="$R/vibe-full-20261206/vibe_webbench_deepseekv41flash1017"
# rejeu du digest à partir du manifeste seul : il décrit 21 tâches, 28 tentatives attestées, 4
# ticks payés, et replie 0 tâche, parce que les transcripts et les réponses ne sont pas dans le
# document (AC4). Avec --root <cellule>, il replie les 21 et réconcilie 4 champs sur 4.
"$P" experiments/scripts/replay_vibe_digest.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --out /tmp/replay-129
```

## Provenance

- Dépôt : `maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization`.
- Run de référence : `experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017/`
  (gitignoré, 220 Mo), 42 `row.json`, 57 exports natifs, 2 fichiers de flux — enregistré à
  `source_code.head = c5c2e01f11234843e71e331b4b0b4509cece7695` (« Replay the Vibe benchmark lane
  onto the realigned base »), un **ancêtre de cette branche**. L'empreinte du worktree
  (`8563a628…`) **est** le digest de l'arbre commité de `c5c2e01`, recalculé par la recette du
  rapport de réconciliation (§11) : ce run a tourné sur cet arbre-là, sans différence non commitée.
- Run de diagnostic : `experiments/results/vibe-full-20261206/vibe_webbench_deepseekv41flash1017/`
  (gitignoré, 90 Mo), 42 `row.json`, 27 exports natifs, 2 fichiers de flux — enregistré à
  `source_code.head = 998fa8b625ed35932c716caf54551bcb4038fce4`, `status:
  completed_with_early_stream_stops`, empreinte de worktree `19bdce92…`. Celle-là, en revanche,
  n'est **pas** celle de l'arbre de `998fa8b` (`6cb45658…`) : son worktree portait au moins une
  différence non commitée (ou un fichier non suivi), disparue. Le manifeste *cite* cette empreinte,
  il ne la prouve pas.
- Modèle : `deepseek-v4-1-flash-1017`, tarif Mistral Standard 0,30 $/Mtok en entrée,
  0,007 $/Mtok en cache lu, 1,20 $/Mtok en sortie, vérifié le 2026-12-06. Une estimation n'est pas
  une facture (`tokeneconomizer/api_pricing.py:1-4`).
