# Pré-expérience #132 — quatre formes de Code Memory écrites à la main

> **Exécutée le 16 décembre 2026.** Quatre courses sur une seule tâche, une par bras, sans
> apprentissage ni stock. Dépense réelle estimée : **0,283 USD** sur un plafond de 0,25 USD par
> bras. Aucun changement du produit, aucune adoption, aucune preuve statistique.

Cet essai répond à la pré-expérience prioritaire de [#132](https://github.com/maurice30120/TokenEconomizer/issues/132) :
« voir si la mémoire change le comportement du LLM », avec quatre sessions indépendantes, un texte
écrit à la main et un contrôle existant pour verdict. Il ne valide ni le mécanisme d'injection, ni
le proposeur, ni la sélection du digest.

## Ce qui a été exécuté

| Dimension | Valeur |
| --- | --- |
| Dépôt et commit | [`pytest-dev/pluggy`](https://github.com/pytest-dev/pluggy) à `93de545c3a31880feaf0f6bb8870b30d602cf681`, arbre extrait **sans `.git`** |
| Tâche | bug réel : `varnames()` retire un `self`/`cls` de tête quand le qualname est pointé, donc un hookspec ou hookimpl `staticmethod` dont le premier paramètre s'appelle `cls` le perd |
| Énoncé | le symptôme public seul, plus la phrase « le comportement des fonctions qui ne sont pas des staticmethods reste inchangé » ; la description de la solution n'a pas été donnée |
| Fichier de départ | `src/pluggy/_decorators.py`, où vit `varnames`, lu dans les quatre bras au premier tour |
| Modèle | `deepseek-v4-1-flash-1017`, identique dans les quatre bras |
| Canal | Vibe CLI 3.2.4, `vibe -p` puis `vibe -c -p` dans le dossier du bras, aucun plugin installé : Code Memory et Micro-skills absents par construction |
| Tours | 2 par bras : lecture, puis livraison et tâche |
| Contrôle | les tests du correctif amont, superposés après la course et jamais montrés (`testing/test_helpers.py`, `testing/test_pluginmanager.py` de `9d42e9d`), exécutés sur la source de chaque bras |
| Plafond | 0,25 USD par bras |

**Le contrôle a été vérifié dans les deux sens, pas seulement attesté.** Sur la source d'origine, les
tests du correctif produisent exactement `3 failed, 95 passed`
(`test_staticmethod_first_param_named_cls`, `test_staticmethod_first_param_named_cls_instance_namespace`,
`test_varnames_staticmethod_first_param_named_cls`) ; sur la source corrigée en amont, la suite passe.
`pluggy` se résout bien dans le `src` du bras noté, jamais dans celui du worktree de notation.

## Les cartes livrées

Écrites par un agent au contexte vierge, sur une copie du seul `src/pluggy/` à ce commit — sans
git, sans tests, sans la solution — puis vérifiées ligne à ligne contre la source de base par le
mainteneur de l'essai. En-tête du produit, identique aux trois bras :
`You're exploring this part of the code. Use the following knowledge from previous sessions to guide your exploration.`

**B — 94 tokens** (123 avec l'en-tête)

> pluggy._decorators.varnames returns the positional parameter names taken from __code__ (split at
> __defaults__) plus the defaulted keyword names. It drops the first positional name when the
> callable is bound, or when the qualname tail after <locals>. is dotted and that name is in
> pluggy._decorators._IMPLICIT_NAMES. Every hookspec and hookimpl argnames tuple comes from it.

**C — 231 tokens** (260 avec l'en-tête)

> pluggy._decorators.varnames calls a function class-scoped when the tail of its qualname after the
> last <locals>. is dotted, and drops the first positional name if the callable is bound or that
> name is in pluggy._decorators._IMPLICIT_NAMES. pluggy._decorators.HookSpec.__init__ and
> pluggy._impl.HookImpl.__init__ both store the resulting tuple, and for a staticmethod
> pluggy._manager._static_hook_attr supplies the bare function, whose dotted qualname still
> triggers the drop, so both end up as ('arg',). pluggy._manager.PluginManager._verify_hook
> compares those tuples and pluggy._caller.HookCaller._verify_all_args_are_provided checks the
> keywords of pluggy._caller.HookCaller.__call__ against spec names only, so nothing flags the
> absent cls. pluggy._execution._multicall then selects positional arguments from
> HookImpl.argnames alone, so cls is never forwarded and the two-parameter function fails for the
> missing arg.

**D — 133 tokens** (162 avec l'en-tête)

> pluggy._decorators.varnames drops a first positional name for bound and dotted-qualname callables
> whose name is in pluggy._decorators._IMPLICIT_NAMES; pluggy._decorators.HookSpec.__init__ and
> pluggy._impl.HookImpl.__init__ store that drop (staticmethods via
> pluggy._manager._static_hook_attr), so pluggy._manager.PluginManager._verify_hook and
> pluggy._caller.HookCaller._verify_all_args_are_provided find no mismatch in
> pluggy._caller.HookCaller.__call__, and pluggy._execution._multicall drops cls and fails for the
> missing arg.

## Résultats

Volumes **après livraison** — les lectures du premier tour appartiennent au bilan de la tâche, pas à
un effet d'injection. Les tokens sont l'estimation du produit (`chars / 4`), pas un tokenizer.

| Bras | Texte | Lectures fichier | Fichiers distincts | Tokens de code (lectures) | Tokens de code (shell) | Tokens totaux de la course | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | aucun | 5 | 4 | 6 798 | 11 668 | 2 673 603 | **résolu** — 229 passed |
| B | carte B | 6 | 4 | 2 685 | 18 975 | 2 679 100 | **résolu** |
| C | carte C | 11 | 9 | 18 178 | 6 935 | 2 687 229 | **non résolu** — 1 failed, 228 passed |
| D | carte D | 9 | 7 | 16 064 | 7 973 | 2 143 396 | **résolu** |

Aucun bras ne relit le fichier de départ plus d'une fois en dehors de la consigne ; les relectures
comptées (1 à 3) sont toutes sur d'autres fichiers. Les commandes shell sont séparées en
`grep`/`cat`/`sed` d'un côté (le code réellement retourné) et `pytest` de l'autre (du texte de test,
pas du code) : c'est le premier chiffre qui compte comme lecture au sens de #132.

**Tous les bras ont convergé sur les mêmes trois fichiers**, ceux-là mêmes que le correctif amont
modifie — `_decorators.py`, `_impl.py`, `_manager.py` — et sur 29 à 41 lignes changées. Le bras sans
mémoire a donc trouvé seul la bonne topologie, sur ce dépôt de 13 modules et 2 100 lignes.

**Pourquoi C échoue.** La carte C nomme neuf symboles, et le bras C a bien élargi son exploration
(`_caller.py`, `_execution.py`, `_hooks.py`, deux fichiers de tests, plus `CLAUDE.md`) : 11 lectures
et 18 178 tokens de code, le plus haut des quatre. Son correctif est sémantiquement le même que
l'amont, mais il nomme son paramètre `is_static` là où le test du correctif appelle
`varnames(..., is_staticmethod=True)`. Les deux tests de comportement du hookspec passent ; seul le
test unitaire de `varnames` échoue, sur le nom du mot-clé.

## La carte est vérifiée, pas crue

Ce que les traces montrent, indépendamment du verdict de chaque bras :

| Bras | Modules nommés par la carte | Modules nommés réellement ouverts | Fichiers édités sans les avoir lus | Première écriture |
| --- | --- | --- | --- | --- |
| A | — | — | aucun | au 22ᵉ effet |
| B | 1 | 1 (deux fois) | **`_impl.py`** | au 23ᵉ effet |
| C | 5 | **5 sur 5** | aucun | au 15ᵉ effet |
| D | 5 | **5 sur 5** | aucun | au 14ᵉ effet |

**Un agent ouvre la carte, il ne s'y fie pas.** Les deux bras qui ont reçu une explication
multi-symboles ont ouvert *chaque* module qu'elle nommait avant d'écrire, et ils ont commencé à
écrire nettement plus tôt (14ᵉ et 15ᵉ effet contre 22ᵉ et 23ᵉ) : la carte donne un plan, pas une
dispense de lecture. Le seul acte de confiance de l'essai est le bras B, qui modifie `_impl.py` sans
l'avoir ouvert — et il résout quand même, parce que le changement attendu y est mécanique.

**Et une carte qui raconte toute la chaîne élargit la surface.** Le bras sans mémoire n'a jamais
ouvert `_caller.py` ni `_execution.py` : le correctif ne les touche pas, la topologie des trois
fichiers modifiés suffisait. C et D les ont ouverts tous les deux, parce que la carte les nommait
comme maillons du mécanisme. C'est là que passe la dépense : la mémoire n'ajoute pas des tokens de
texte (0,06 % du total), elle ajoute des modules à inspecter — deux ici, sans aucun gain sur les
fichiers effectivement modifiés, qui sont les mêmes dans les quatre bras.

## Ce que cet essai dit

- **Rien ne montre une lecture évitée, et C montre l'inverse.** Les tokens de code retournés après
  livraison vont de 18 466 (A) à 25 113 (C) : le bras sans mémoire est le plus économe, le bras à
  carte fonctionnelle le plus dépensier. Un écart entre quatre courses uniques est un signal, pas une
  mesure.
- **La carte la plus riche a nui ici.** C est la seule course non résolue, et la seule à avoir
  élargi le périmètre à cinq fichiers de production plus deux fichiers de tests. La carte a orienté
  l'exploration vers des symboles exacts, mais a aussi ouvert une surface plus large que la tâche.
- **La concision n'a pas coûté de justesse.** D, 42 % plus courte que C à contenu égal, résout la
  tâche. Sur ces quatre courses, la forme dense se comporte mieux que la forme développée.

## Ce qu'il ne dit pas

- **Ce n'est pas une validation du produit.** La carte a été livrée dans un tour utilisateur, pas
  dans un bloc de résultat d'outil ; elle est en prose, pas dans la ligne JSON que produit la
  livraison réelle ; aucun apprentissage, aucun stock, aucun proposeur n'est en jeu.
- **C ne serait pas délivrée telle quelle.** À 260 tokens avec l'en-tête, elle dépasse le plafond de
  sélection de 150 tokens par appel du produit, qui ne retiendrait pas cette carte.
- **Une course par bras.** Aucun test statistique, aucune répétition, aucune généralisation à un
  autre dépôt ni à une autre tâche. L'écart observé est un signal à répéter ou à abandonner.
- **Le plafond de dépense n'a pas été imposé par le CLI.** `deepseek-v4-1-flash-1017` n'a pas de prix
  déclaré dans `~/.vibe/config.toml`, donc `--max-price 0.25` est inerte et `cost_usd` sort à 0,0.
  Le plafond a été tenu par un calcul après chaque course, à partir de l'usage de l'export et des
  tarifs de `tokeneconomizer/api_pricing.py` ; le total est resté à 0,283 USD.
- **Un échantillon de dépôt, un seul.** pluggy est petit et sa topologie est connue d'un modèle ; le
  résultat « tous les bras trouvent les mêmes fichiers » ne se transporte pas à un dépôt où la
  navigation coûte cher.

## Dépense

| Bras | Entrée fraîche | Entrée en cache | Sortie | Tokens totaux | Coût estimé | La même course sans cache |
| --- | --- | --- | --- | --- | --- | --- |
| A | 54 456 | 2 585 856 | 33 291 | 2 673 603 | 0,07439 USD | 0,83 USD |
| B | 49 235 | 2 601 600 | 28 265 | 2 679 100 | 0,06690 USD | 0,83 USD |
| C | 57 761 | 2 604 160 | 25 308 | 2 687 229 | 0,06593 USD | 0,83 USD |
| D | 111 437 | 2 008 576 | 23 383 | 2 143 396 | 0,07555 USD | 0,66 USD |
| **Total** | **272 889** | **9 800 192** | **110 247** | **10 183 328** | **0,28276 USD** | **3,15 USD** |

**97,3 % de l'entrée est servie par le cache**, et 383 136 tokens seulement sont utiles (entrée
fraîche plus sortie) sur 10 183 328. Le volume vient de la répétition du prompt à chaque étape :
chaque bras renvoie toute sa conversation, d'où 2,1 à 2,7 millions de tokens pour une tâche qui
tient en un fichier de 356 lignes. La carte livrée n'y pèse rien — 123, 260 et 162 tokens avec
l'en-tête, moins de 0,06 % du total d'un bras.

**Le plafond de 0,25 USD par bras n'a donc borné qu'un prix, pas un volume.** Aux tarifs d'entrée
pleine, la même exécution aurait coûté 3,15 USD, douze fois le plafond, sans qu'aucune course change
d'un token. Un plafond de dépense sur ce modèle mesure la chance d'un cache, pas la consommation
réelle : c'est le nombre de tokens utiles qu'une autorisation devrait aussi borner.

Tarifs de référence (`https://docs.mistral.ai/inference/pricing`, relevés le 2026-12-06) : 0,30 USD
par million en entrée, 0,007 en lecture de cache, 1,20 en sortie.

## Reproduction

```bash
# une copie du dépôt sans historique, par bras
git clone https://github.com/pytest-dev/pluggy && git -C pluggy checkout 93de545
for arm in A B C D; do mkdir -p arm$arm && git -C pluggy archive 93de545 | tar -x -C arm$arm; done

# tour 1 : la lecture de départ, identique partout
vibe --workdir armA --trust --model deepseek-v4-1-flash-1017 --max-price 0.25 \
  --auto-approve --output json --output-dir out/A/turn1 \
  -p "Read src/pluggy/_decorators.py in this checkout, end to end. Do not edit anything, do not run the tests yet, and do not explore other files."

# tour 2 : la carte du bras, puis la tâche (aucune carte pour A)
vibe --workdir armA --trust -c --max-price 0.25 --auto-approve \
  --output json --output-dir out/A/turn2 -p "$(cat task.md)"

# notation : les tests du correctif amont, jamais montrés au bras
cd pluggy && git worktree add ../check 9d42e9d && cd ../check
for arm in A B C D; do
  PYTHONPATH=../arm$arm/src python -m pytest testing -q --tb=no
done
```
