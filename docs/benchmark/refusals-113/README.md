# Paquet d'étude — refus de Code Memory, seeds 1 et 2 (#113)

Tout ce qui est nécessaire pour comprendre, vérifier et rejouer le diagnostic des refus de la suite
de #107. Établi le 2026-12-08, base `integration/96-vibe-stabilization` @ `52733a9`.

## Pourquoi ces fichiers sont dans le dépôt

`CLAUDE.md` interdit de committer des sorties de run (« transcripts, rows, streams, figures
rendered from runs and tables derived from them stay out of git »). Ce dossier est une **dérogation
explicite et assumée** à cette règle : le mainteneur a demandé le paquet dans le dépôt pour le
débrief. Il est isolé sous `docs/benchmark/refusals-113/`, ne remplace aucune figure du papier, et
n'alimente ni `README.md` ni `docs/assets/`. S'il faut revenir à la règle, supprimer ce dossier
suffit : rien d'autre ne le lit.

## Inventaire

| fichier | quoi |
|---|---|
| `debrief.md` | **à lire en premier.** Read-out complet : coût, variance entre rejeux, les 23 cartes, qualité, niveau de preuve, stock seed 0, limites, suite |
| `refusals.jsonl` | les 23 cartes refusées du **rejeu 2** (complet) : seed, tick, motif, id, claim entier, `sources`, `proofs` typées avec `sha256`, verdict contre l'arbre final |
| `refusals-run1.jsonl` | les 23 du **rejeu 1** : claims tronqués à 160 caractères, pas de type de preuve. Gardé parce que le commentaire de #113 cite ses chiffres |
| `stock-seed0.json` | les 3 cartes admises par le run, claim entier, preuves avec `sha256`, tenue sur les arbres finaux des trois seeds |
| `quality.json` | métriques des deux rejeux, variance entre eux, matrice du stock, coûts |
| `s1/`, `s2/` | artefacts bruts du rejeu 2 : `report.json`, `rows.json`, **`replies.json`** (réponse intégrale du proposeur) |
| `run1-truncated/` | artefacts bruts du rejeu 1, incomplets par construction |
| `build_debrief.py` | régénère `refusals*.jsonl`, `stock-seed0.json` et `quality.json`. Aucun appel réseau |

## Les chiffres qui comptent

| | |
|---|---:|
| coût du rejeu 1 | 0,0524 USD |
| coût du rejeu 2 | 0,0576 USD |
| **cumulé** | **0,1100 USD** |
| ledger #107 après ces deux rejeux | 2,4422 USD sur 50 |
| refus par rejeu | 23 (seed 1 : 12, seed 2 : 11) — **identique aux deux rejeux** |
| cartes communes aux deux rejeux | **2 sur 44** |
| identifiants distincts par rejeu | 23 |
| cartes citant `index.js` | 18 / 23 |
| preuves de type `file` / `symbol` (rejeu 2) | 44 / 5 |
| preuves de déclaration qui résolvent encore | **5 / 5** (toutes sur `libs/auth.js`) |
| cartes tenant octet pour octet dans l'arbre final | 0 / 23 |
| cartes citant un fichier encore présent | 22 / 23 |
| stock seed 0 : preuves tenant sur son propre arbre final | 3 / 4 |
| stock seed 0 : preuves tenant sur l'arbre seed 1 | 0 / 4 |
| stock seed 0 : preuves tenant sur l'arbre seed 2 | 0 / 4 |

## Le résultat en une phrase

Deux rejeux du même fold, avec les mêmes prompts, produisent la même cadence de refus et
presque aucune des mêmes cartes : « les 23 refus » ne désigne aucun objet récupérable. Ce qui
discrimine n'est pas la formulation des cartes — elles sont bonnes — mais leur niveau de preuve :
les preuves de fichier entier sur `index.js`, réécrit par chaque tâche, ne survivent pas ; les
preuves de déclaration sur `libs/auth.js` survivent toutes.

## Reproduction

```bash
R=~/Documents/POC/CodeTOUR+Economiser/TokenEconomizer
cd docs/benchmark/refusals-113
"$R/.venv/bin/python" build_debrief.py          # régénère les fichiers de données

# contrôle gratuit : la seed 0 a gardé son journal, le rejeu doit reproduire ses 9 refus
"$R/.venv/bin/python" "$R/experiments/scripts/diagnose_code_memory_refusals.py" \
  --series ~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only/expressjs_s0 \
  --calls ~/te_data/results/logs/optimizer_calls.jsonl --out /tmp/s0
```

## Provenance

- Dépôt : `maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization` @ `52733a9`.
- Corpus : `~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only/`
  (`expressjs_s0`, `expressjs_s1`, `expressjs_s2`).
- Modèle : `deepseek-v4-1-flash-1017`, tarif 0,30 $/Mtok en entrée, effectifs en équivalents-entrée.
- Script de diagnostic : PR #117. Constat publié sur #113.
