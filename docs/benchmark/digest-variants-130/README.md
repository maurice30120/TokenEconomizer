# Variantes de sélection du digest A–G : cinq cycles déclarés, aucun cycle attesté (#130)

Rejeu hors ligne du **10 décembre 2026**, branche `ticket/130-variant-harness`. Aucun appel modèle,
aucun réseau, aucun Docker. Le rejeu est
[`experiments/scripts/replay_digest_variants.py`](../../../experiments/scripts/replay_digest_variants.py) ;
ses chiffres sont dans [`report.json`](report.json), ses 18 tests dans
[`experiments/tests/test_replay_digest_variants.py`](../../../experiments/tests/test_replay_digest_variants.py)
et la page est épinglée à sa sortie par
[`experiments/tests/test_digest_variants_report.py`](../../../experiments/tests/test_digest_variants_report.py).

> **Cinq cycles déclarés, pas cinq cycles enregistrés.** La comparaison A–G porte sur
> `experiments/tests/fixtures/digest-variants-cycles.json`, dont chaque octet est écrit par
> `materialise` à partir du document : aucune trace d'agent, aucune session de campagne, aucune
> fixture « courte » qui serait une trace réelle raccourcie. Elle dit ce que chaque ordre ferait de
> **ces** unités, jamais ce qu'il fera d'un dépôt réel.
>
> **Le corpus attesté est absent et la page le dit.** Le seul corpus que ce rejeu sait lire est
> `docs/benchmark/vibe-20261206/manifest.json` ; ses traces sont hors git (#129 AC4), et le rejeu
> compte alors **28 transcriptions sur 28 et 28 racines de tentative sur 28 manquantes**, refuse de
> publier un chiffre A–G (`cycles: []`, `totals: {}`, code de sortie 1) et nomme le remède. Un zéro
> n'est jamais publié : un corpus absent n'est pas un corpus qui a évité du travail.
>
> **Cette page n'autorise aucune dépense et aucun changement produit.** Le chiffrage de collecte de
> [la section dédiée](#un-chiffrage-de-collecte--une-proposition-qui-nautorise-rien) est une
> proposition ; B et E ont été écartées par [l'ADR-0003](../../adr/0003-proposer-sees-only-recurrent-new-code.md)
> (« considered, and not implemented », « None in the code ») et ne sont mesurées ici qu'hors ligne,
> sans conséquence produit. La décision d'adopter ou non une variante est #131.

> **Écart signalé, comme le demande le cadre commun : ce rejeu tourne sur l'hôte, pas en conteneur.**
> Le passage remplacé est la décision du 9 décembre consignée dans [#130](https://github.com/maurice30120/TokenEconomizer/issues/130)
> — « Tout nouveau rejeu ou test est exécuté sous Docker après #137 » — que le cadre commun
> ([`../README.md`](../README.md#cadre)) reprend sous la forme « tout passage contradictoire est
> signalé comme remplacé, avec un lien vers la décision commune » ; la décision commune est celle du
> 8 décembre 2026 sur la priorité Docker (#137, ligne « Priorité Docker » du tableau des décisions de
> [`../README.md`](../README.md#décisions)). **Pourquoi cet écart** : #137 demande Docker pour toute
> exécution qui lance quelque chose à attester, et ce rejeu ne lance rien — il lit une fixture
> déclarée et les primitives pures du produit, sans réseau, sans appel modèle, sans dépôt de code à
> attester et sans état à reprendre. Ce que l'écart coûte est nommé et non dissimulé : **le critère 1
> de #130** (un rapport qui atteste son exécution Docker) **n'est pas satisfait**, et il le restera
> tant que ce rejeu n'aura pas de lancement en conteneur — un travail qu'aucune ligne de cette page
> n'autorise à sauter.

## Ce que le rejeu compare, et où il se branche

Le digest sélectionne deux fois et ne classe jamais : `Digest.absorb` garde les **8 sessions** les
plus récentes, et `_retain` garde les observations d'une session — **16 000 caractères par session**,
pas par cycle — dans l'ordre de lecture, en s'arrêtant à la première qui ne tient pas. La sélection
n'a donc rien à faire tant que le plafond n'est pas dépassé, et c'est la seule situation que ce
rejeu mesure.

Chaque variante est un **réordonnancement** des observations consolidées que `session_unit` remet à
`_retain`, chargées par le `_retain` du produit lui-même : aucune variante n'invente une unité,
n'en édite une, ni ne dépasse le plafond. `_retain` est résolu comme global de module à l'appel
(le seam qu'utilise déjà `replay_vibe_digest._RetentionProbe`), donc `tokeneconomizer/` n'est pas
modifié. `Digest._shown` ne serait pas un seam — `Digest.evidence` lit `session["units"]`
directement — et c'est `session["units"]`, jamais `_shown`, que ce rejeu interroge.

| variante | ce qu'elle ordonne |
| --- | --- |
| A | chronologie, c'est-à-dire le `_retain` du produit : le contrôle, jamais une réécriture |
| B | récurrence seule (lectures et sessions par `(chemin, version)`, les compteurs du produit) |
| C | groupes : ce qu'**une** Knowledge Comment a joint, entier et contigu |
| D | signaux de compréhension : lecture complète, lecture partielle recoupée, commentaire présent |
| E | nouveauté : le code qu'une proposition antérieure a déjà montré passe en dernier, jamais exclu |
| F | les quatre combinés, rangs moyens, aucune lecture de l'ordre de lecture comme cinquième vote |
| G | F sans la récurrence |

Deux contrôles rendent le tableau lisible, et aucun n'est une affirmation : les entrées sont
comparées à celles d'un fold **sans variante** session par session — **15 sessions vérifiées, 0
divergente** — et A est comparé au même fold — **0 cycle où le contrôle diffère du produit**. Si l'un
des deux bougeait, le rejeu refuse de conclure (`RuntimeError`) plutôt que de publier un tableau
dont le contrôle n'est pas le produit.

## La comparaison A–G sur entrées identiques

Fenêtre **8 sessions**, plafond **16 000 caractères par session**, cinq cycles et quinze sessions.
Le matériel consolidé, identique pour toutes les variantes, est de **17 observations, 17 refs, 16
symboles, 16 485 caractères d'extraits** (16 822 caractères chargés au plafond, chemins, refs et
commentaires compris).

| variante | obs. | refs | sym. | extraits (car.) | charge du plafond (car.) | perdus (obs / refs / sym.) | récupérés (obs / refs / sym.) | prompt rendu (car.) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| A — chronologie (aujourd'hui) | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 61 416 |
| B — récurrence seule | 16 | 16 | 16 | 525 | 846 | 1 / 1 / 0 | 1 / 1 / 1 | 29 214 |
| C — groupes | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 61 416 |
| D — signaux de compréhension | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 61 416 |
| E — nouveauté | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 61 416 |
| F — les quatre combinés | 16 | 16 | 16 | 525 | 846 | 1 / 1 / 0 | 1 / 1 / 1 | 29 214 |
| G — F sans la récurrence | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 61 416 |

C, D, E et G **coïncident avec A sur ces entrées** — ce sont des chiffres mesurés, pas des lignes
recopiées — et B coïncide avec F. La raison est unique et vaut d'être lue avant les totaux : le
plafond ne mord qu'à **un seul endroit**, la session `s4` du cycle 2, où une lecture complète de
15 960 caractères (`src/big.py`, lue une fois) et une lecture de 74 caractères (`src/late.py`, lue
dans deux sessions) ne tiennent pas ensemble. Seuls les ordres sensibles à la récurrence (B, F)
préfèrent la petite lecture récurrente ; les autres gardent l'ordre de lecture et la grosse lecture.
Ce n'est donc pas « quatre variantes sans effet » : c'est **une décision, et un seul cycle où elle se
présente**. La **fenêtre** de huit sessions, elle, ne dépend d'aucune variante : elle déborde au
cycle 4, et elle déborde de la même façon pour tous les ordres (voir
[la section dédiée](#quand-la-fenêtre-déborde-lautre-sélection)) ; ce que cela retire au prompt
n'est donc pas imputable à une sélection.

`extraits` est le code que le proposeur lirait ; `charge du plafond` est ce que le budget paie
(chemins, refs et commentaires compris). Les deux diffèrent de 320 caractères pour A : les confondre
créditerait une variante de caractères qu'elle n'a pas libérés. `sym.` compte les preuves de
déclaration portées par les observations retenues, une par observation : les deux lectures de
`src/late.py` de B prouvent chacune `later`, d'où le 16 sans qu'une déclaration distincte apparaisse.

### Cycle par cycle

Même fenêtre, même plafond, même matériel ; `perdus` et `récupérés` se lisent contre A.

| cycle | variante | obs. | refs | sym. | extraits (car.) | charge (car.) | prompt (car.) | perdus (o/r/s) | récupérés (o/r/s) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 0 | A | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | B | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | C | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | D | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | E | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | F | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | G | 1 | 1 | 1 | 29 | 47 | 4 368 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | A | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | B | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | C | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | D | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | E | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | F | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | G | 3 | 3 | 3 | 93 | 199 | 5 416 | 0 / 0 / 0 | 0 / 0 / 0 |
| 2 | A | 2 | 2 | 1 | 16 034 | 16 067 | 22 186 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | B | 2 | 2 | 2 | 148 | 182 | 6 085 | 1 / 1 / 0 | 1 / 1 / 1 |
| 2 | C | 2 | 2 | 1 | 16 034 | 16 067 | 22 186 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | D | 2 | 2 | 1 | 16 034 | 16 067 | 22 186 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | E | 2 | 2 | 1 | 16 034 | 16 067 | 22 186 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | F | 2 | 2 | 2 | 148 | 182 | 6 085 | 1 / 1 / 0 | 1 / 1 / 1 |
| 2 | G | 2 | 2 | 1 | 16 034 | 16 067 | 22 186 | 1 / 1 / 1 | 0 / 0 / 0 |
| 3 | A | 1 | 1 | 1 | 41 | 60 | 22 400 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | B | 1 | 1 | 1 | 41 | 60 | 6 299 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | C | 1 | 1 | 1 | 41 | 60 | 22 400 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | D | 1 | 1 | 1 | 41 | 60 | 22 400 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | E | 1 | 1 | 1 | 41 | 60 | 22 400 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | F | 1 | 1 | 1 | 41 | 60 | 6 299 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | G | 1 | 1 | 1 | 41 | 60 | 22 400 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | A | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | B | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | C | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | D | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | E | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | F | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | G | 9 | 9 | 9 | 214 | 358 | 7 046 | 0 / 0 / 0 | 0 / 0 / 0 |

Le cycle 2 est le seul cycle saturé : **2 observations retenues sur 3 consolidées, 16 067
caractères chargés pour un plafond de 16 000 par session**, et un prompt rendu de 22 186
caractères. Saturer le budget et gonfler le prompt ne sont pas la même mesure : le prompt porte les
cinq sessions de la fenêtre, pas la seule session saturée.

Le cycle 4 ne dépasse aucun plafond — il en fait sortir : ses neuf sessions font déborder la
fenêtre, et le tableau ci-dessus ne montre que ce que la rétention a gardé de ce cycle. Ce que la
fenêtre, elle, a déposé est mesuré à part, dans
[« Quand la fenêtre déborde »](#quand-la-fenêtre-déborde-lautre-sélection).

## Démarrage à froid contre cycles ultérieurs

Le premier cycle est le démarrage à froid : une session, la fenêtre à 1. Les quatre suivants sont
les cycles ultérieurs. Toutes les variantes sont identiques au démarrage à froid — il n'y a rien à
ordonner quand une seule observation existe — et ne se séparent qu'ensuite.

| période | cycles | variantes | obs. | refs | sym. | extraits (car.) | prompt (car.) |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| démarrage à froid | 1 | A–G (identiques) | 1 | 1 | 1 | 29 | 4 368 |
| cycles ultérieurs | 4 | A, C, D, E, G | 15 | 15 | 14 | 16 382 | 57 048 |
| cycles ultérieurs | 4 | B, F | 15 | 15 | 15 | 496 | 24 846 |

La fenêtre **monte à 6** aux cycles 0 à 3, puis **déborde au cycle 4** : le rejeu mesure donc les
deux sélections, la rétention dans une session et la fenêtre entre sessions. Les deux sont tenues
séparées à dessein : `kept` ne compte que ce que la rétention a gardé, et les compteurs de la
fenêtre sont publiés à part, parce qu'une éviction n'est la décision d'aucune variante.

## Quand la fenêtre déborde, l'autre sélection

`Digest.absorb` garde les **8 sessions** les plus récentes, classées par le message utilisateur le
plus récent de chacune — jamais par ordre d'arrivée. Le cycle 4 replie **neuf** sessions : la
fenêtre en dépose sept, et ce qu'elles emportent est mesuré.

| cycle | sessions déposées par la fenêtre | ce qu'elles emportent (obs / refs / sym. / extraits / charge) | ce que la fenêtre garde après (obs / charge) |
| ---: | --- | --- | --- |
| 0 à 3 | aucune | — | voir le tableau par cycle |
| 4 | 7 — `s0`, `s1`, `s2`, `s3`, `s4`, `s5` et `late` | 8 / 8 / 7 / 16 227 / 16 427 | 8 / 304 |

Ce que ce cas montre, et rien de plus :

- **l'ordre de la fenêtre est le temps, pas l'arrivée.** `late` est repliée en dernière et datée
  avant les huit sessions que la fenêtre tient : elle sort à l'instant où elle entre. Une fenêtre
  qui garderait « les huit dernières repliées » l'aurait gardée, et le rejeu l'aurait comptée à
  tort. Les six autres sorties sont les sessions des cycles 0 à 3, que les huit nouvelles
  remplacent une à une.
- **la fenêtre dépose, la rétention choisit.** Aucune variante ne peut retenir `late` : elles
  réordonnent les observations d'une session, et la fenêtre dépose la session entière. Le tableau
  par cycle montre du reste le cycle 4 identique sous les sept variantes.
- **ce qui sort peut être gros.** Les sept sessions déposées emportent 16 427 caractères chargés,
  dont la lecture complète de `src/big.py` (15 960) : le prompt du cycle 4 tombe à 7 046
  caractères alors que celui du cycle 3 en faisait 22 400. Une fenêtre qui déborde ne fait pas que
  changer qui est cité : elle change l'ordre de grandeur du prompt, et ce rejeu le publie sans
  l'imputer à une sélection.
- **rien ici ne dit qu'une fenêtre de huit convient.** Un seul débordement, sur une fixture
  déclarée, ne mesure ni la fréquence des débordements ni leur effet sur un dépôt réel.

### F contre G : l'apport marginal de la récurrence

| | cycle 0 | cycle 1 | cycle 2 | cycle 3 | cycle 4 | total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| refs retenus identiques (F = G) | oui | oui | **non** | oui | oui | 1 cycle sur 5 |
| Δ observations | 0 | 0 | 0 | 0 | 0 | 0 |
| Δ refs | 0 | 0 | 0 | 0 | 0 | 0 |
| Δ symboles | 0 | 0 | +1 | 0 | 0 | +1 |
| Δ extraits (car.) | 0 | 0 | −15 886 | 0 | 0 | −15 886 |
| Δ prompt (car.) | 0 | 0 | −16 101 | −16 101 | 0 | −32 202 |

L'apport marginal de la récurrence tient dans **un cycle sur cinq** : au cycle 2, F et G gardent le
même nombre d'observations et de refs mais **des refs différentes**, et F prouve un symbole de plus
pour 15 886 caractères d'extraits de moins. Le Δ du cycle 3 est un report : la fenêtre du cycle 3
contient ce que le cycle 2 y a mis, donc les deux orders rendent des prompts différents alors que le
cycle 3 ne perd rien. Un tableau de totaux appellerait le cycle 2 « sans effet » : c'est pourquoi le
rejeu compte un cycle comme différent dès que les refs diffèrent, même à compteurs égaux.

## Avant / après

Deux paires seulement, parce que seules B et F retiennent autre chose que A. Les paires ne portent
que des chemins, des refs et des caractères — jamais le code, qui n'est pas à cette page.

| cycle | variante | avant : ce que A retient | après : ce que la variante retient |
| ---: | --- | --- | --- |
| 2 | B | `src/late.py` (`s3/0.0`, 91 car.) et `src/big.py` (`s4/0.0`, 15 976 car.) | `src/late.py` (`s3/0.0`, 91 car.) et `src/late.py` (`s4/0.1`, 91 car.) |
| 2 | F | `src/late.py` (`s3/0.0`, 91 car.) et `src/big.py` (`s4/0.0`, 15 976 car.) | `src/late.py` (`s3/0.0`, 91 car.) et `src/late.py` (`s4/0.1`, 91 car.) |

Les caractères cités sont la **charge du plafond** ; les extraits correspondants sont 91, 15 960 et
74. Ce que la paire montre, et rien de plus : l'ordre récurrent garde la lecture qui revient et
laisse partir le fichier lu une fois, dans l'unique session où les deux ne tiennent pas ensemble.

## Le garde de refus, mesuré

Aucune variante ne doit rendre citable une preuve **écartée** ou **périmée**. Deux choses sont
vérifiées cycle par cycle contre le digest que la variante a réellement rendu : chaque ref que sa
rétention a écarté est `out-of-digest` pour elle (`Digest.evidence` est l'arbitre, jamais `_shown`),
et chaque couple `(ref, symbole)` qu'elle résout est un couple que le **matériel consolidé complet**
résout aussi.

| variante | refs écartés | dont encore résolubles | symboles interrogés | résout plus que le matériel complet | preuves périmées retenues | violations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 2 | 0 | 29 | 0 | 0 | 0 |
| B | 2 | 0 | 30 | 0 | 0 | 0 |
| C | 2 | 0 | 29 | 0 | 0 | 0 |
| D | 2 | 0 | 29 | 0 | 0 | 0 |
| E | 2 | 0 | 29 | 0 | 0 | 0 |
| F | 2 | 0 | 30 | 0 | 0 | 0 |
| G | 2 | 0 | 29 | 0 | 0 | 0 |

Les sept sommes publiées par la ligne de commande — « 14 dropped refs, 205 symbols asked » — sont
la **somme des sept variantes** (7 × 2 refs, 5 × 29 + 2 × 30 symboles), pas une mesure par
variante : par variante, c'est 2 refs écartés et 29 symboles interrogés (30 pour B et F, qui
retiennent une observation de plus). Aucun ref écarté ne résout, aucune variante ne résout plus
que le matériel complet, aucune violation. `stale_kept` vaut 0 **parce que les cinq racines sont
présentes** (5 cycles sur 5) et que les preuves y tiennent ; sur un corpus dont les racines
manquent, ce compteur est `null`, jamais 0 — un arbre absent n'est pas une preuve périmée.

## H et I, hors du tableau

H n'est pas une sélection et I n'est pas mesurable sans un changement produit : aucune des deux
n'entre dans le tableau A–G, et `separate: ["H", "I"]` le déclare dans le document.

**H — alléger le rendu.** Mesuré sur le rendu du produit, section par section, jamais sur une copie
du renderer.

| mesure (H) | valeur |
| --- | ---: |
| prompt rendu par A | 61 416 |
| section `instructions` | 17 295 |
| section `sessions` | 5 638 |
| section `excerpts` | 36 551 |
| section `comments` | 1 382 |
| section `signals` | 550 |
| indentation (`json.dumps(..., indent=1)`) | 1 742 |
| prompt re-rendu **sans** la section des commentaires | 60 729 |
| économisé par le non-rendu des commentaires | 687 |

Ce que H retirerait est donc de deux ordres : 1 742 caractères d'indentation, qui ne changent aucun
contenu, et 687 caractères de commentaires — soit **1,1 % du prompt**, à comparer aux 16 000
caractères de code que le même budget charge par session.

**I — découper un groupe qui ne tient pas, par symbole.** Rapportée **bloquée**, avec les compteurs
qui disent pourquoi : une lecture complète est une preuve de fichier sans carte par déclaration
(`_entry` n'émet pas la liste des symboles, la question ouverte de #130), et `Digest.evidence` n'a
aucun contrat pour citer une sous-plage d'une lecture complète.

| mesure (I) | valeur |
| --- | ---: |
| statut | `blocked` |
| observations écartées par le plafond (A) | 1 |
| dont lectures complètes | 1 |
| déclarations qu'elles portent | 1 |
| extraits écartés (car.) | 74 |
| volume récupérable | **N/A** |

`recoverable_extract_chars` vaut `null` et non 0 : ce qu'un découpage récupérerait n'est pas mesuré,
faute de contrat pour le citer. Le mesurer demande un changement produit, donc une décision, pas un
rejeu.

## Coût de calcul et de stockage, par variante

Ce qui est mesuré, dans les unités du rejeu :

| variante | stockage : extraits retenus (car.) | calcul : prompt rendu (car.) |
| --- | ---: | ---: |
| A, C, D, E, G | 16 411 | 61 416 |
| B, F | 525 | 29 214 |

Ce qui n'est **pas** mesuré : aucun dollar par variante. Le rejeu ne fait aucun appel payant ; aucun
run payant par variante n'existe, et un tarif appliqué à un prompt que personne n'a envoyé serait
une estimation déguisée en mesure. Le plafond de 50 USD (#107) reste à 2,4422 USD publiés au
8 décembre 2026, non réconciliés avec la dépense Vibe du 6 décembre
([`../README.md`](../README.md#budget)).

## Le corpus attesté n'est pas là

Le manifeste est dans git, ses traces non (#129 AC4). La commande, telle quelle :

```bash
python experiments/scripts/replay_digest_variants.py \
  --manifest docs/benchmark/vibe-20261206/manifest.json --out /tmp/replay-130-corpus
```

Sa sortie, telle quelle — les deux chemins absolus sont abrégés en `<dépôt>` — et son code de sortie
**1** :

```text
source: manifest <dépôt>/docs/benchmark/vibe-20261206/manifest.json
  run replay-20261206 (reference), cell knowledge-only/calculator_s0, declared {'tasks': 21, 'attempts': 28, 'ticks': 4, 'candidates': 0, 'state_counters': {'digest_sessions': 0, 'extractors': 0, 'facts': 0, 'forgotten': 0, 'last_propose': 19, 'now': 21, 'opt_tokens': 22763.613333333335}}
  corpus root <dépôt>/docs/benchmark/vibe-20261206
absent: 28 of 28 attested transcripts, 28 of 28 attempt roots
no A-G figure is published: a corpus that is not there is not a corpus that avoided work
28 of 28 attested transcripts and 28 of 28 attempt roots are missing: no variant saw an input, so no A-G figure is published (remedy: TE_KEEP_WORKSPACES=1, #129 AC4)
```

Le document écrit alors ne contient **aucun** chiffre A–G : `cycles: []`, `totals: {}`,
`cold_start: null`, `later: null`, `recurrence_marginal: null`, `guard: {}`, `examples: []`,
`slimming: null`, `symbolic_split: null`. Le compteur de présence, lui, est mesuré et publié :
28 tentatives attestées, 0 transcription présente, 28 manquantes, 0 racine présente, 28 manquantes.
Ces 28 tentatives sont celles du run `replay-20261206` (21 tâches, 4 ticks de proposeur,
0 candidat) ; le corpus est mono-fichier et **explicitement non représentatif** de la valeur de
Knowledge ([`vibe-20261206/README.md`](../vibe-20261206/README.md)).

Aucun chiffre A–G de cette page ne porte donc sur un dépôt réel : la seule chose que le corpus
attesté établit ici est son absence.

## Un chiffrage de collecte — une proposition qui n'autorise rien

Pour obtenir des traces représentatives, il faut une exécution qui **garde ses espaces de travail**
(`TE_KEEP_WORKSPACES=1`, #129 AC4) et dont les transcriptions sont archivées hors git. Le tableau
ci-dessous est une **proposition**, pas un plan approuvé : elle n'autorise aucune dépense et ne
remplace ni le plan préalable de [`campaign-plan-151`](../campaign-plan-151/README.md) ni la
qualification #136.

| quoi | valeur proposée | base |
| --- | --- | --- |
| bras | `knowledge-only` | les quatre bras de [`../README.md`](../README.md) ; c'est le seul qui remplit un digest |
| dépôts | `django` (40 tâches) et `sphinx` (44 tâches) | les deux plus gros groupes des **277** tâches figées ([`te-workload-136`](../te-workload-136/README.md)) |
| Series | **2** — un dépôt, un bras, seed 0, un ordre figé | [Benchmark Series](../../../GLOSSARY.md) |
| tâches | **84** (40 + 44) | ci-dessus |
| cadence de proposeur | 5 conversations terminées, soit 8 puis 9 ticks | [ADR-0006](../../adr/0006-product-and-benchmark-proposer-cadences.md) ; le premier tick tombe à la 4ᵉ conversation |
| conservation | `TE_KEEP_WORKSPACES=1`, transcriptions hors dépôt | #129 AC4 |
| coût agent, **plancher** | ≈ **1,91 USD** (84 × 0,0227442) | prix unitaire attesté le 6 décembre : 0,477627292 USD pour 21 tâches mono-fichier |
| coût proposeur, **plafond** | ≈ **0,17 USD** (17 × 0,0099) | prompt borné par le plafond : 8 × 16 000 + 3 459 caractères d'instructions = 131 459 caractères ≈ 32 865 jetons à 0,30 $/Mtok, à 4 caractères par jeton (`pricing.py`), soit ≈ 0,0099 USD le tick |
| **total, plancher** | ≈ **2,08 USD** | sous les 47,5578 USD restants du plafond de 50 USD |
| stockage | 84 tentatives, jusqu'à 252 avec les 2 relances autorisées, un espace de travail chacune | disque, non facturé ; **taille non mesurée**, aucun espace de travail de tâche TE n'est dans le dépôt |

Le plancher agent vient d'un corpus **mono-fichier** : une tâche TE lit un dépôt de plusieurs
centaines de fichiers, donc le vrai prix unitaire est plus haut et inconnu. Le run book le mesure sur
**une** tâche payante avant tout lancement (`experiments/README.md`, « One paid task ») ; c'est cette
mesure, et non ce tableau, qui fixe le chiffre. Deux dépôts et non quatre, une seed et non trois :
c'est le minimum qui remplit la fenêtre de 8 sessions et fait tourner un cycle, la comparaison A–G
n'ayant besoin que de traces gardées, pas de quatre bras.

## Les critères d'acceptation de #130, un par un

| critère | verdict | preuve, ou absence nommée |
| --- | --- | --- |
| 1. Le rapport atteste son exécution Docker et les cycles/cadences du corpus ; aucune reconstruction ne présente un cycle historique par tâche comme un cycle natif par conversation | **non satisfait** | **Aucun Docker** : le rejeu tourne sur l'hôte, sans conteneur, et l'écart est signalé en tête de page comme remplaçant la décision du 9 décembre ([#130](https://github.com/maurice30120/TokenEconomizer/issues/130), « Tout nouveau rejeu ou test est exécuté sous Docker après #137 »). **Aucun cycle attesté** : `cycles: []`. La seconde moitié est tenue par l'absence : il n'y a aucun cycle à présenter, donc aucune reconstruction à confondre |
| 2. Aucun appel modèle ; primitives natives du digest et du fold, sans modifier le module digest | satisfait | `runner=None`, `model="replay"`, aucun import réseau ni Docker ; `_retain`, `Digest`, `Digest.evidence`, `session_unit`, `_entry`, `_proposal_prompt`, `verify_proof`, `symbol_proofs_in` appelés et non copiés ; `tokeneconomizer/` inchangé sur la branche |
| 3. A–G sur les mêmes entrées, fenêtre et plafond identiques, sélection seulement en cas de dépassement | satisfait sur ces cinq cycles | 15 sessions vérifiées, 0 divergente ; contrôle identique au produit sur 0 cycle près ; fenêtre 8 et plafond 16 000 par session ; les cycles 0, 1 et **4** ne perdent rien à la rétention, et le cycle 4 fait déborder la **fenêtre**, identique sous les sept variantes ([mesure](#quand-la-fenêtre-déborde-lautre-sélection)) |
| 4. Par variante et par cycle : observations, refs et symboles retenus, perdus et récupérés, volume d'extraits et volume de prompt **réellement rendu** | satisfait, avec la réserve du volume | tableaux ci-dessus, 35 lignes ; le volume est le rendu **du digest**, pas un prompt de tick payant (voir les limites) |
| 5. Bilan démarrage à froid / cycles ultérieurs et comparaison F contre G | satisfait sur ces cinq cycles | sections dédiées ; 1 cycle sur 5 où F et G retiennent des refs différentes |
| 6. Les cas limites de la spec couverts par des fixtures de sessions courtes | satisfait | sept cas déclarés dans la fixture (démarrage à froid, sessions courtes, cycle sans perte, session qui sature le plafond, groupe joint par une Knowledge Comment, cycle à deux sessions, cycle dont les sessions font déborder la fenêtre) ; 18 tests |
| 7. Aucune variante ne rend citable une preuve écartée ou périmée, vérifié par des tests | satisfait sur ce corpus | tableau du garde : 0 ref écarté résoluble, 0 résolution au-delà du matériel complet, 0 périmée ; `test_no_variant_makes_a_dropped_ref_citable`, `test_no_variant_resolves_a_symbol_the_digest_would_not`, `test_a_stale_proof_stays_unadmittable_under_every_variant` |
| 8. Le rapport se termine par une recommandation motivée et le coût de calcul et de stockage de chaque variante | **non satisfait** | **aucune recommandation** : elle demanderait un corpus représentatif, et la décision appartient à #131 ; les coûts sont donnés en caractères (stockage = extraits, calcul = prompt rendu) et **aucun dollar par variante n'existe**, faute de run payant |
| surveillance de la saturation du digest (décision du 8 décembre) | **partiellement satisfait** | mesurés : volume avant/après rétention par cycle, plafond et session saturée (cycle 2), preuves écartées encore valides à l'instant du cycle (0). **non mesurés** : nombre et part de sessions saturées, répartition des caractères entre code, chemins, refs et commentaires, concentration par fichier et part du plus gros fichier — l'instrument en est `experiments/scripts/diagnose_knowledge_stock.py` (#111), et cette page ne les invente pas |
| question ouverte : granularité des preuves | nommée, non tranchée | `_entry` n'émet pas de liste de symboles pour une lecture complète ; c'est exactement ce qui bloque I (`recoverable_extract_chars: null`). La mesure par cycle, dépôt et langage que la question demande relève de #136 |

## Limites de lecture

- **Le volume de prompt publié est le rendu du digest, et rien de plus.** Le fold ne lance aucun
  proposeur : il n'admet rien, donc le catalogue de Knowledge est vide
  (`prompt_volume.catalogue_entries: 0`) et le document le déclare. Les 61 416 caractères de A sont
  ce que le digest coûte, jamais ce qu'un tick payant a envoyé, et jamais une économie.
- **Aucune cadence de tick n'est modélisée.** Chaque cycle est rendu, quatre fois, alors qu'un
  proposeur réel ne tire qu'à sa cadence : les 61 416 caractères ne sont pas ce qu'une cadence de 5
  paierait.
- **Un débordement de fenêtre, pas une politique de fenêtre.** La fenêtre déborde une fois, au
  cycle 4 d'une fixture déclarée : ce rejeu mesure ce qu'une éviction dépose et ce qu'elle laisse,
  jamais la fréquence des débordements sur un corpus réel, ni le fait que huit soit le bon chiffre.
- **Les chiffres portent sur un matériel écrit pour l'occasion.** `src/big.py` est un fichier de
  15 960 caractères de commentaires : il sature le plafond et ne prouve aucune déclaration. La
  fixture est choisie pour exercer les cas limites, pas pour représenter du code.
- **`sym.` compte des preuves par observation**, pas des déclarations distinctes.
- **Aucun chiffre A–G n'existera avant qu'un run garde ses espaces de travail** : c'est le remède
  nommé ci-dessus, et le run qui le produira reste à autoriser.

## Reproduire

```bash
python experiments/scripts/replay_digest_variants.py \
  --fixtures experiments/tests/fixtures/digest-variants-cycles.json --out /tmp/replay-130
python experiments/scripts/replay_digest_variants.py --publish docs/benchmark/digest-variants-130 \
  --fixtures experiments/tests/fixtures/digest-variants-cycles.json \
  --manifest docs/benchmark/vibe-20261206/manifest.json
python -m pytest -o addopts='' -q experiments/tests/test_replay_digest_variants.py
python -m pytest -o addopts='' -q experiments/tests/test_digest_variants_report.py
```

La deuxième commande est **la seule qui écrive `report.json` de ce dossier** : `--publish` est le
writer unique de la forme publiée, et il rassemble en **une** invocation les deux moitiés du
document — la comparaison de la fixture et l'absence du corpus attesté. Sans `--manifest` il
s'arrête au lieu de publier une absence que personne n'a regardée. Le document ne porte ni horodatage
ni chemin de la machine (chemins relatifs au dépôt, `sha256` des octets que git stocke), donc la
troisième et la quatrième commande peuvent le régénérer dans un répertoire temporaire et exiger les
mêmes octets. La première commande, elle, écrit le document **de diagnostic** dans `--out` et
imprime le tableau : c'est elle qui sert à lire, pas à publier.

Tout cela est hors ligne et ne touche ni au corpus ni au dépôt. `report.json` de ce dossier ne porte
que des compteurs, des empreintes `sha256` et des chemins : jamais une transcription, jamais un
extrait, jamais un prompt.

**Ce que les empreintes sont, exactement** — le `sha256` des octets **les fins de ligne ramenées à
LF**, c'est-à-dire les octets que git stocke, jamais ceux du poste de travail. La règle n'est pas
cosmétique : ce clone pose `core.autocrlf=true`, donc la fin de ligne d'un fichier dépend de la
façon dont il est arrivé sur le disque — un fichier écrit sur place garde LF, le même fichier
extrait par git arrive en CRLF — et une empreinte calculée sur les octets bruts ne serait
reproductible que dans le worktree qui l'a écrite. La règle ci-dessus vaut sans git, sans
`.gitattributes` et sans `core.autocrlf`, et elle coïncide avec `git cat-file blob HEAD:<chemin>`
pour les deux fichiers. Les deux valeurs épinglées sont
`a294f69a00be38eb365b868652f556857227e18826928949b6fca51b9a7a4a85` pour la fixture et
`2336390aed7b98b006b00693d054ccde3c955d54ddcae9a25135cee2a868643e` pour le manifeste.

## Ce que cette page ne conclut pas

- **Elle ne conclut pas qu'une variante vaut mieux qu'une autre.** Sur quatre cycles déclarés, B et F
  retiennent 525 caractères d'extraits contre 16 411 et rendent un prompt de 29 214 caractères contre
  61 416 ; elle ne dit pas si c'est mieux, seulement ce que c'est. La décision est #131.
- **Elle ne conclut rien sur du code réel.** Aucune ligne de cette page ne vient d'un dépôt d'agent.
- **Elle ne conclut pas que la récurrence est un bon signal.** ADR-0003 l'a écartée comme règle
  produit ; le seul chiffre publié ici est ce que F ajoute à G, mesure qu'une décision ultérieure
  aurait à contrer, pas une recommandation.
- **Elle ne conclut pas que le garde suffit.** Il vérifie ce que la rétention écartée ne peut plus
  citer et ce qu'aucune variante ne résout au-delà du matériel complet ; il ne dit rien de la
  qualité des preuves, et une preuve valide n'est pas une preuve utile.
- **Elle ne conclut pas que H économise.** 687 caractères de commentaires et 1 742 d'indentation sur
  61 416 : aucun contenu, et aucun effet mesuré sur ce que le proposeur produirait.
- **Elle ne conclut pas sur I**, qui reste bloquée par un contrat manquant.
