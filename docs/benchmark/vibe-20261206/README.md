# Manifeste de provenance — rejeu Vibe du 6 décembre 2026 (#129)

`manifest.json` rattache chaque ligne — les 42 `row.json` des deux bras, **baseline comprise** — et
chacune de ses 57 tentatives à la trace native dont elle vient : un chemin relatif, un `sha256` et
un nombre d'octets. C'est le document que le rapport de réconciliation
(`docs/benchmark/vibe-20261206-reconciliation.md`) cite champ par champ, et celui dont
`experiments/scripts/replay_vibe_digest.py --manifest` recharge le corpus.

> **Corpus de diagnostic, explicitement non représentatif** (#136). `replay-20261206` est un run de
> fumée historique sur `calculator`, un projet mono-fichier : il atteste que la chaîne Vibe →
> Web-Bench → Knowledge tourne et que ses compteurs se réconcilient. Il ne mesure pas la valeur de
> Knowledge et aucune de ses figures ne s'y prête.

## Pourquoi ce fichier est dans le dépôt

`CLAUDE.md` interdit de committer des sorties de run (« transcripts, rows, streams, figures
rendered from runs and tables derived from them stay out of git »). Ce fichier n'en est pas une :
il ne contient **aucun contenu de run**, seulement des références vérifiables — chemin relatif au
cell, `sha256`, nombre d'octets — et des compteurs déjà publiés par `row.json` et `_streams`
(l'usage par token, le tarif, les verdicts et les dollars, que
`experiments/tests/fixtures/vibe-20261206-rows.jsonl` versionne déjà).

Il est isolé sous `docs/benchmark/vibe-20261206/`, **ne remplace aucune figure du papier** et
n'alimente ni `README.md` ni `docs/assets/`. Il ne duplique pas le fixture : le fixture porte le
contenu des lignes, le manifeste porte le rattachement aux traces, que le fixture n'a pas.

Pour revenir à la règle : supprimer ce dossier suffit. Rien du produit ne le lit ; seul
`experiments/tests/test_vibe_corpus_manifest.py` l'ouvre, et il échoue alors franchement plutôt que
de passer à vide.

## Inventaire

| fichier | quoi |
|---|---|
| `manifest.json` | le manifeste, `schema: vibe-corpus-manifest/1`. Enveloppe du run, les deux cellules et leurs compteurs de mécanisme, le ledger du proposeur, puis `lines[42]` avec `verdicts`, `usage`, `cost`, `tokens`, `attempts[]` et les références natives. |
| `README.md` | ce fichier : pourquoi il est là, comment le régénérer, comment le lire |

## Régénérer

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
C=~/Documents/TokenEconomizer/experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017
"$P" experiments/scripts/manifest_vibe_corpus.py --tree "$C" \
  --out docs/benchmark/vibe-20261206/manifest.json
```

`experiments/scripts/manifest_vibe_corpus.py` est le **seul** écrivain du schéma. Il est hors ligne :
aucun modèle, aucun réseau, aucune horloge — le manifeste versionné doit rester identique octet pour
octet à une régénération du même arbre, donc aucun champ ne bouge entre deux exécutions :

```bash
"$P" experiments/scripts/manifest_vibe_corpus.py --tree "$C" --out /tmp/m.json
cmp /tmp/m.json docs/benchmark/vibe-20261206/manifest.json    # silencieux = identique
```

## Comment le lire

* `schema` — la version du document ; un lecteur refuse ce qu'il ne connaît pas.
* `generator` — le script et la raison de l'absence d'horodatage.
* `corpus` — l'arbitrage : run de fumée historique, `representative: false`, mono-fichier,
  explicitement non représentatif de la valeur de Knowledge (#136). Il voyage avec l'artefact pour
  qu'un lecteur qui n'ouvre que le manifeste l'apprenne aussi.
* `envelope` — ce que le run a dit de lui-même (`run_manifest.json`) : modèle, provider, version de
  Vibe, `source_code.{head, worktree_sha256}`, révision Web-Bench, campagne, tarif. `recorded_results`
  est le résumé **écrit à côté du run** : ce n'est pas la source de vérité des figures, qui viennent
  des lignes via `experiments/scripts/aggregate.py`.
* `cells[]` — une entrée par (bras, projet, seed) : `series`, `knowledge_config`, `state` (chemin,
  `sha256`, compteurs lus), `stream` (chemin, `sha256`, lignes), `ledger` (`per_task_totals` sommé,
  `cumulative_final` lu en **valeur finale**), `delivery`, et `proposer_tokens` sous ses trois formes.
* `ledger` — les ticks payés du proposeur : nombre, coût, `by_task`, candidats par tâche, `sha256` de
  chaque réponse. **Jamais la réponse elle-même**, ni le prompt.
* `lines[]` — une entrée par `row.json`, triée par `source_path` : `verdicts`, `usage`, `cost`
  (`agent_usd`, `proposer_usd`, `total_usd` — les deux ne se mélangent jamais), `tokens` (les trois
  colonnes d'effective tokens de l'index), le transcript concaténé en référence, `attempts[]`, et
  `native_trace` / `native_export` de la dernière tentative.
* `lines[].attempts[]` — `id`, `index`, `attested`, `attribution` (`recorded` quand la ligne nomme
  elle-même la session, `mtime-order` quand seul l'ordre des exports la sépare), `native_trace`,
  `native_export`, `transcript`, `root`, et `reason`.

### Les quatre raisons, et ce que `null` veut dire

Une tentative non rattachable est listée avec **une** raison ; elles ne se confondent jamais :

| `reason` | ce qu'elle dit |
|---|---|
| `unreached` | le flux Web-Bench s'est arrêté plus tôt : rien n'a jamais tourné |
| `no-attempt-attestation` | le bras n'atteste aucune identité de tentative (baseline) : seule la trace existe, l'ordre des exports est une déduction par mtime |
| `root-released` | la tentative est attestée et sa trace est là, mais son Benchmark Workspace a été libéré : ses preuves ne sont plus re-vérifiables |
| `trace-absent` | la tentative est attestée et nommée, mais aucune session native n'existe |

`reason: null` est la seule valeur qui dise « attestée, tracée **et** vérifiable ». Sur ce corpus il
n'y en a aucune : 28 tentatives `root-released`, 29 `no-attempt-attestation`, 0 `trace-absent`,
0 `unreached`.

## Ce que le manifeste ne contient pas

Aucun prompt, aucune réponse de modèle, aucun transcript, aucun journal natif, aucun `export.json`
recopié, aucun `config` Vibe, aucun chemin absolu, aucune identité de machine, aucun secret.

Les champs `*.path` sont relatifs au cell ; le log du proposeur, lui, vit une enveloppe au-dessus,
d'où son `../logs/optimizer_calls.jsonl`. Les champs `*.rel` sont relatifs à ce que le lecteur tient
déjà : le répertoire de la tentative pour une référence de tentative (`vibe-export-…/session`,
`transcript-attempt1.jsonl`), le cell pour une référence de cellule (`knowledge_state/<série>.json`,
`_streams/<…>.jsonl`), l'enveloppe pour le log du proposeur. Un lecteur qui n'a que `source_path`
résout donc tout le reste sans connaître l'emplacement du corpus.

## Le vérifier

```bash
P=~/Documents/TokenEconomizer/.venv/bin/python
"$P" -m pytest experiments/tests/test_vibe_corpus_manifest.py -q
# réconciliation contre les exports natifs, si le corpus est sur cette machine
"$P" experiments/scripts/native_export_check.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json \
  --root ~/Documents/TokenEconomizer/experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017
# rejeu du digest à partir du manifeste seul
"$P" experiments/scripts/replay_vibe_digest.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --out /tmp/replay-129
```

## Provenance

- Dépôt : `maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization`.
- Corpus : `experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017/` (gitignoré,
  220 Mo), 42 `row.json`, 57 exports natifs, 2 fichiers de flux.
- Run enregistré à `source_code.head = c5c2e01f11234843e71e331b4b0b4509cece7695` (« Replay the
  Vibe benchmark lane onto the realigned base »), qui **est un ancêtre de cette branche**, 75
  commits en arrière. L'empreinte du worktree, en revanche, n'est pas recalculable : le digest de
  l'arbre de `c5c2e01` vaut `1507f768…`, pas le `8563a628…` enregistré, donc l'arbre du run portait
  au moins une différence non commitée (ou non suivie) et cet état a disparu. Le manifeste *cite*
  l'empreinte, il ne la prouve pas.
- Modèle : `deepseek-v4-1-flash-1017`, tarif Mistral Standard 0,30 $/Mtok en entrée,
  0,007 $/Mtok en cache lu, 1,20 $/Mtok en sortie, vérifié le 2026-12-06. Une estimation n'est pas
  une facture (`tokeneconomizer/api_pricing.py:1-4`).
