# Vibe 3.2.7 — matrice des capacités ToolPrune (#256)

Mesure du **19 décembre 2026**, pour [#256](https://github.com/maurice30120/TokenEconomizer/issues/256),
sous la spec [#255](https://github.com/maurice30120/TokenEconomizer/issues/255). Audit local seulement :
aucun changement produit, aucun appel à un modèle hébergé et aucune dépense.

## Protocole

Le harnais utilise un fournisseur OpenAI-compatible scripté sur `127.0.0.1`, le modèle `fake`, le même
prompt pour tous les scénarios, les connecteurs désactivés, la télémétrie et les vérifications de mise à
jour coupées. Chaque famille compare `baseline`, `disabled` puis `restored` dans le même `VIBE_HOME`.
La version mesurée est **vibe 3.2.7**.

Trois fixtures locales sont utilisées :

- l’outil intégré `bash` ;
- un serveur MCP stdio `fixture` qui déclare `alpha` et `beta` ;
- un plugin natif `fixture-plugin` dont le `mcp.json` déclare les mêmes outils et dont les
  `toolOverrides` demandent `alpha_direct` en `direct_and_programmatic` et `beta_programmatic` en
  `programmatic`.

Une dernière famille combine le plugin avec un serveur MCP utilisateur distinct, `userfixture`, pour
mesurer la portée des réglages. Les définitions « directes » sont celles du tableau `tools` de la
première requête. Les outils MCP programmatiques sont mesurés séparément par `search_tool_functions`
(`best_match`, puis `details`) et par leur appel via `run_typescript`.

La baseline intégrée contient 11 définitions : `todo`, `unified_harness_scratchpad`, `web_fetch`,
`search_tool_functions`, `run_typescript`, `wait`, `read_file`, `write_file`, `edit`, `bash`, `skill`.

## Outils intégrés

| Réglage mesuré | Définitions reçues | Exécution de Bash | Portée et restauration |
| --- | --- | --- | --- |
| `--disabled-tools bash` | `bash` reste présente, liste inchangée | **`tool_denied`** | Limitée à l’invocation ; sans le flag, l’exécution revient |
| `--enabled-tools read_file` | **11 → 8** : `todo`, `unified_harness_scratchpad` et `web_fetch` disparaissent ; `bash`, `write_file` et `edit` restent | **`tool_denied`** | Limitée à l’invocation ; sans le flag, les 11 définitions et l’exécution reviennent |
| `disabled_tools = ["bash"]` dans `config.toml` | `bash` reste présente, liste inchangée | **`tool_denied`** | Persistant entre les sessions du même home ; supprimer la ligne restaure l’exécution |
| `enabled_tools = ["read_file"]` dans `config.toml` | Mêmes **11 → 8** retraits partiels que le flag CLI | **`tool_denied`** | Persistant entre les sessions du même home ; supprimer la ligne restaure la baseline |
| `[tools.bash] permission = "never"`, sans `--auto-approve` | `bash` reste présente | **`tool_denied`** | Baseline et restauration avec `permission = "always"` : l’exécution revient |
| Même `permission = "never"`, avec `--auto-approve` | `bash` reste présente | **Exécutée** | Dans ce run headless, `--auto-approve` l’emporte sur `never` |

L’exécution de `write_file` et `edit` n’a pas été forcée : leur présence dans la requête ne dit rien de
leur autorisation. La portée multi-dépôts d’un fichier utilisateur n’a pas été testée ; seule la
persistance entre sessions dans le même home est mesurée ici.

**Conséquence :** aucun des filtres Bash testés ne retire sa définition tout en refusant seulement son
exécution. Les filtres `disabled_tools` et `enabled_tools` testés refusent l’appel, et `enabled_tools`
retire seulement trois définitions périphériques dans cette fixture. Ils n’établissent donc pas un
levier général de réduction du contexte pour les outils intégrés.

## MCP et plugins

| Réglage mesuré | Recherche et déclarations | Appel via `run_typescript` | Portée et restauration |
| --- | --- | --- | --- |
| Baseline MCP | Aucune définition `fixture` dans le `tools` initial ; `best_match` trouve `mcp_fixture.alpha` et `.beta`, `details` en charge 2 | `alpha` et `beta` exécutés | Témoin |
| `disabled_tools` global avec `mcp_fixture.alpha` | Aucun changement : 2 trouvés, 2 chargés | Les deux exécutés | **Aucun effet mesuré** pour cette graphie |
| `disabled_tools` global avec `mcp_fixture_alpha` | Aucun changement | Les deux exécutés | **Aucun effet mesuré** pour cette graphie |
| `disabled_tools` global avec `alpha` | Aucun changement | Les deux exécutés | **Aucun effet mesuré** pour cette graphie |
| `disabled_tools = ["alpha"]` dans `[[mcp_servers]]` | Seul `mcp_fixture.beta` reste ; `details` en charge 1 | `alpha` indisponible, `beta` exécuté | Ciblée au serveur et à l’outil ; supprimer la ligne restaure les deux |
| `disabled = true` dans `[[mcp_servers]]` | Aucun outil trouvé, aucune déclaration chargée | Les deux indisponibles | Ciblée au serveur ; supprimer la ligne restaure les deux |
| `enable_mcp = false` | Aucun outil MCP ou de plugin trouvé dans la famille combinée | Les deux outils du plugin sont indisponibles | Coupe les deux sources MCP mesurées ; rétablir `true` restaure les quatre outils de la famille combinée |
| `disabled_plugins = ["fixture-plugin"]` | Les outils du plugin disparaissent ; dans la famille combinée, `mcp_userfixture.alpha` et `.beta` restent, avec 2 déclarations chargées au lieu de 4 | Les appels du plugin sont indisponibles | Ciblée au plugin nommé, sans retirer le MCP utilisateur ; retirer le réglage restaure le plugin |
| `toolOverrides` demandant une exposition directe | **Aucune définition directe du plugin observée** dans le `tools` initial ; les outils apparaissent comme `mcp_fixture.alpha` et `.beta` programmatiques | Les deux exécutés dans la baseline | Exposition directe **non confirmée** sur ce runtime headless ; aucun retrait direct ne peut être affirmé |

« Indisponible » signifie ici que l’appel programmatique échoue parce que la fonction ou son namespace
n’existe plus. Ce n’est pas un `tool_denied` de politique d’approbation. Les trois graphies globales
testées ne prouvent pas que toute autre expression régulière ou glob serait sans effet.

## Réversibilité

Le run compte **40 invocations dans 12 familles**. Pour chaque famille, le harnais compare la baseline et
la restauration sur : les noms du premier `tools`, les définitions directes de la fixture, le statut Bash,
les noms de recherche triés, le nombre de déclarations chargées et les statuts d’appel MCP. **Toutes les
comparaisons passent**, y compris après retrait de `disabled_plugins`, de `enable_mcp = false` et des
réglages par serveur.

La famille combinée établit deux portées distinctes : désactiver le plugin laisse les deux outils
`mcp_userfixture` visibles, tandis que `enable_mcp = false` retire les outils du plugin et ceux du
serveur utilisateur.

## Conséquences pour #255 et #257

- Les leviers de **retrait** mesurés sont le réglage par serveur MCP (`disabled` ou `disabled_tools`),
  l’interrupteur global `enable_mcp` et la désactivation d’un plugin entier.
- Les leviers Bash testés sont des leviers d’**exécution**, pas de retrait de définition. Une économie de
  tokens ne peut pas leur être attribuée sans une mesure séparée.
- `enabled_tools` a un effet partiel sur les définitions périphériques, mais pas sur le noyau
  `read_file`/`write_file`/`edit`/`bash` dans cette fixture.
- L’exposition directe demandée par `toolOverrides` n’est pas confirmée sur Vibe 3.2.7 headless. Le mode
  interactif, les autres versions et les autres types de composants de plugin restent à mesurer.
- Cette issue ne mesure ni tokens, ni coût, ni facture. Ces mesures appartiennent à #259.

## Reproduire

Avec Vibe sur `PATH` :

```bash
vibe --version
python3 scripts/vibe_toolprune_harness.py --output /tmp/vibe-toolprune-256/report.json
```

La commande crée des homes et dépôts temporaires, démarre uniquement des serveurs sur la boucle locale,
et n’utilise aucune clé distante. Sans `--output`, il imprime seulement le résumé. Le JSON contient les
noms d’outils et les résultats des fixtures, pas les prompts ni les transcriptions.

Vérifications effectuées pour cette page :

- commande ci-dessus : exit 0 sur **vibe 3.2.7**, 40 invocations et toutes les restaurations conformes ;
- `.venv/bin/python -m pytest tests/test_vibe_toolprune_driver.py tests/test_vibe_driver.py` :
  **9 passed** ;
- `.venv/bin/python -m pytest tests experiments/tests` : **4598 passed, 50 skipped**.

Source des résultats : `/tmp/vibe-toolprune-256/report.json`, produit par cette commande le 19 décembre
2026 et volontairement non versionné. Cette page ne prouve pas les comportements d’autres versions,
d’un mode interactif, d’autres fixtures, ni une économie de tokens ou de coût.
