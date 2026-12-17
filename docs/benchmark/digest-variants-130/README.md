# Variantes de sélection du digest A–G : cinq cycles déclarés, aucun cycle attesté (#130)

Le **16 décembre 2026**, le [rejeu](../../../experiments/scripts/replay_digest_variants.py)
a produit [report.json](report.json) dans un conteneur `--network none`, sans modèle ni plugin.
Le code symbolique de référence est celui du commit `234d6a13b35f5b3244883fef43ba51168149c690`.
L'image est celle du `Dockerfile` suivi du dépôt, construite **avec** le réseau — l'installation de
l'analyseur syntaxique en a besoin — puis rejouée **sans** lui, et nommée `te-188-symbolic` pour que
les commandes de cette page et l'exécution désignent la même image. Voir
[Reproduire](#reproduire) pour la commande de construction et l'ID qu'elle a produit.

Le document **atteste lui-même** cette exécution, au lieu que cette page l'affirme : son bloc
`environment` est projeté de ce que le processus a observé de son propre run à l'instant de
publier, jamais d'une option. Il y a vu le marqueur `/.dockerenv`, un `/proc/net/route` à **0
route** (l'en-tête seul) et l'interpréteur **3.12.16**. Un `--publish` lancé sur l'hôte écrit le
même fichier au bloc près : `lane: host` et le même compteur de routes à `null` **avec son motif**
— macOS n'a pas de `/proc` — ce qui sépare les deux couloirs sans rien supposer.
Ce que le bloc prouve : `--publish` a tourné dans un conteneur dont la table de routage ne porte
aucune route, sous l'interpréteur qu'il nomme, et la même invocation a écrit tous les autres
chiffres du fichier. Ce qu'il ne prouve pas : l'**image** — aucun identifiant d'image n'est
observable de l'intérieur, donc l'image épinglée est nommée par cette page et par le `Dockerfile`,
pas par ce run — et rien du corpus, qui est la même fixture déclarée dans les deux couloirs.

La date et l'ID de l'image vivent donc ici, et le JSON n'en porte aucun des deux : le document reste
sans horodatage pour être identique octet pour octet d'un checkout à l'autre, et un identifiant
d'image n'y serait pas une mesure mais une déclaration. De tout ce paragraphe, le bloc ne garde
qu'une phrase : ce dont il est la projection ; un document machine atteste, il ne plaide pas.
`digest-variants-report/2` est la version du schéma qui ajoute ce bloc.

Les cinq cycles sont des lots synthétiques. Chaque lot déclenche un rendu local, sans proposition
ni admission. Les 28 transcriptions Calculator manquent. TE #160, CL et ExpressJS restent séparés,
avec résultats A–G **N/A** faute de sessions et captures attestées exploitables.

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
| C | groupes : ce qu'**un** Code Memory Comment a joint, en priorité, sans fermeture transitive. Le plafond peut couper le groupe |
| D | signaux de compréhension : lecture seule, commentée, puis commentée et suivie d’un Edit ou Write réussi sur le même chemin (Claude uniquement) |
| E | nouveauté : le dernier rendu seul donne les noms qualifiés déjà montrés par chemin et version. Une relation nouvelle reste prioritaire |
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
| A — chronologie (aujourd'hui) | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 27 898 |
| B — récurrence seule | 16 | 16 | 16 | 525 | 846 | 1 / 1 / 0 | 1 / 1 / 1 | 27 672 |
| C — groupes | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 27 898 |
| D — signaux de compréhension | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 27 898 |
| E — nouveauté | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 27 898 |
| F — les quatre combinés | 16 | 16 | 16 | 525 | 846 | 1 / 1 / 0 | 1 / 1 / 1 | 27 672 |
| G — F sans la récurrence | 16 | 16 | 15 | 16 411 | 16 731 | 1 / 1 / 1 | 0 / 0 / 0 | 27 898 |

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

`extraits` est le contenu brut retenu avant rendu symbolique ; `charge du plafond` est ce que le budget paie
(chemins, refs et commentaires compris). Les deux diffèrent de 320 caractères pour A : les confondre
créditerait une variante de caractères qu'elle n'a pas libérés. `sym.` compte les preuves de
déclaration portées par les observations retenues, par observation : les deux lectures de
`src/late.py` de B prouvent chacune `later`, d'où le 16 sans qu'une déclaration distincte apparaisse.

### Cycle par cycle

Même fenêtre, même plafond, même matériel ; `perdus` et `récupérés` désignent respectivement les pertes du vivier et les gains contre A.

| cycle | variante | obs. | refs | sym. | extraits (car.) | charge (car.) | prompt (car.) | perdus (o/r/s) | récupérés (o/r/s) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 0 | A | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | B | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | C | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | D | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | E | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | F | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 0 | G | 1 | 1 | 1 | 29 | 47 | 4 432 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | A | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | B | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | C | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | D | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | E | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | F | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 1 | G | 3 | 3 | 3 | 93 | 199 | 5 217 | 0 / 0 / 0 | 0 / 0 / 0 |
| 2 | A | 2 | 2 | 1 | 16 034 | 16 067 | 5 835 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | B | 2 | 2 | 2 | 148 | 182 | 5 722 | 1 / 1 / 0 | 1 / 1 / 1 |
| 2 | C | 2 | 2 | 1 | 16 034 | 16 067 | 5 835 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | D | 2 | 2 | 1 | 16 034 | 16 067 | 5 835 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | E | 2 | 2 | 1 | 16 034 | 16 067 | 5 835 | 1 / 1 / 1 | 0 / 0 / 0 |
| 2 | F | 2 | 2 | 2 | 148 | 182 | 5 722 | 1 / 1 / 0 | 1 / 1 / 1 |
| 2 | G | 2 | 2 | 1 | 16 034 | 16 067 | 5 835 | 1 / 1 / 1 | 0 / 0 / 0 |
| 3 | A | 1 | 1 | 1 | 41 | 60 | 5 978 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | B | 1 | 1 | 1 | 41 | 60 | 5 865 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | C | 1 | 1 | 1 | 41 | 60 | 5 978 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | D | 1 | 1 | 1 | 41 | 60 | 5 978 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | E | 1 | 1 | 1 | 41 | 60 | 5 978 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | F | 1 | 1 | 1 | 41 | 60 | 5 865 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 | G | 1 | 1 | 1 | 41 | 60 | 5 978 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | A | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | B | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | C | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | D | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | E | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | F | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 | G | 9 | 9 | 9 | 214 | 358 | 6 436 | 0 / 0 / 0 | 0 / 0 / 0 |

Une session sur quinze sature (6,67 %), `s4` au cycle 2. Sa charge maximale avant rétention
atteint 16 067 caractères, dont 16 034 de contenu brut, 21 de chemins et 12 de refs.
A en garde 15 976. Le fichier `big.py` représente 99,54 % du contenu initial de la session
mais ne déclare rien. Après déduplication sur la fenêtre, A et B montrent tous deux 163 caractères
de code et quatre déclarations dont trois répétées. Les prompts complets font 5 835 et 5 722
caractères. La différence vient des métadonnées.

`saturation` détaille les charges et pertes par session, les concentrations par fichier et la part
maximale, les extensions et les origines. Le vivier et la rétention comptent les occurrences
de symboles par observation. Le rendu compte les noms dans les entrées et fragments du catalogue.
La part de test utilise les répertoires test/tests/__tests__, les noms test_*, *_test.py et
les infixes .test. ou .spec. Aucun fichier de test dans ces cinq lots Python. Un test dédié
vérifie la disparition du code de production après un long commentaire sur une lecture de test.
Propositions, admissions, refus réels et livraisons restent N/A.

## Démarrage à froid contre cycles ultérieurs

Le premier cycle est le démarrage à froid : une session, la fenêtre à 1. Les quatre suivants sont
les cycles ultérieurs. Toutes les variantes sont identiques au démarrage à froid — il n'y a rien à
ordonner quand une seule observation existe — et ne se séparent qu'ensuite.

| période | cycles | variantes | obs. | refs | sym. | extraits (car.) | prompt (car.) |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| démarrage à froid | 1 | A–G (identiques) | 1 | 1 | 1 | 29 | 4 432 |
| cycles ultérieurs | 4 | A, C, D, E, G | 15 | 15 | 14 | 16 382 | 23 466 |
| cycles ultérieurs | 4 | B, F | 15 | 15 | 15 | 496 | 23 240 |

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
- Sous A, les sept sessions évincées emportent 16 427 caractères chargés.
  Le prompt passe pourtant de 5 978 à 6 436 caractères. Le rendu symbolique avait
  déjà omis le contenu du fichier sans déclaration.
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
| Δ prompt (car.) | 0 | 0 | −113 | −113 | 0 | −226 |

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

Les caractères cités sont la **charge du plafond** ; les extraits correspondants sont 74, 15 960 et
74. Ce que la paire montre, et rien de plus : l'ordre récurrent garde la lecture qui revient et
laisse partir le fichier lu une fois, dans l'unique session où les deux ne tiennent pas ensemble.

## Le garde de refus, mesuré

Aucune variante ne doit rendre citable une preuve **écartée** ou **périmée**. Deux choses sont
vérifiées cycle par cycle contre le digest que la variante a réellement rendu : chaque ref que sa
rétention a écarté est `out-of-digest` pour elle (`Digest.evidence` est l'arbitre, jamais `_shown`),
et chaque couple `(ref, symbole)` qu'elle résout est un couple que le **matériel consolidé complet**
résout aussi.

| variante | refs écartés | dont encore résolubles | symboles interrogés | résout plus que le matériel complet | preuves périmées retenues | violations | refs écartés encore valides |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 2 | 0 | 29 | 0 | 0 | 0 | 2 |
| B | 2 | 0 | 30 | 0 | 0 | 0 | 2 |
| C | 2 | 0 | 29 | 0 | 0 | 0 | 2 |
| D | 2 | 0 | 29 | 0 | 0 | 0 | 2 |
| E | 2 | 0 | 29 | 0 | 0 | 0 | 2 |
| F | 2 | 0 | 30 | 0 | 0 | 0 | 2 |
| G | 2 | 0 | 29 | 0 | 0 | 0 | 2 |

Les **2 refs écartés sont encore valides sur 2 vérifiables (100 %)** sous chaque variante :
une au cycle 2 après rétention, une au cycle 4 après éviction de fenêtre. Aucun ne peut être cité
par le digest qui l'a écarté. La validité du code est mesurée séparément de sa présence dans le
prompt et ne prouve pas l'utilité de l'observation. `guard.dropped_validity` conserve les comptes
par cycle ; une racine absente rend la fraction **N/A**, avec son motif, jamais zéro.

Les sept sommes publiées par la ligne de commande — « 14 dropped refs, 205 symbols asked » — sont
la **somme des sept variantes** (7 × 2 refs, 5 × 29 + 2 × 30 symboles), pas une mesure par
variante : par variante, c'est 2 refs écartés et 29 symboles interrogés (30 pour B et F, qui
retiennent une observation de plus). Aucun ref écarté ne résout, aucune variante ne résout plus
que le matériel complet, aucune violation. `stale_kept` vaut 0 **parce que les cinq racines sont
présentes** (5 cycles sur 5) et que les preuves y tiennent ; sur un corpus dont les racines
manquent, ce compteur est `null`, jamais 0 — un arbre absent n'est pas une preuve périmée.

Les refs du tableau concernent les nouvelles sessions. Les sept refs des sessions précédentes
évincées au cycle 4 sont suivies à part dans `previous_refs_evicted`. En comptant aussi ces
évictions, huit couples ref et déclaration écartés sur huit vérifient encore leur preuve
pour chaque variante, aucun ne résout dans le digest réduit. Le contrôle utilise la racine
attestée de lecture et les instantanés synthétiques par lot. Une preuve valide ne garantit
aucune utilité. Les preuves de fichier des refs restent une mesure historique distincte.

## H et I, hors du tableau

**H — alléger le rendu.** Mesuré sur le rendu du produit, section par section, jamais sur une copie
du renderer.

| mesure (H) | valeur |
| --- | ---: |
| prompt rendu par A | 27 898 |
| section `instructions` | 18 165 |
| section `sessions` | 4 062 |
| section `excerpts` | 3 992 |
| section `comments` | 1 199 |
| section `signals` | 480 |
| indentation du rendu (espaces de tête) | 0 |
| prompt re-rendu **sans** la section des commentaires | 27 394 |
| économisé par le non-rendu des commentaires | 504 |

La section `instructions` porte, depuis #220, la règle de qualification des symboles que le texte
livré doit nommer ; les commits `1e2170f` et `65fd9ba` l'ont ensuite resserrée, et le rendu du digest
est du JSON compact. Le prompt mesuré ici est donc plus court que celui de la première publication
de #130, et c'est ce qui décale ses volumes : les compteurs de rétention, eux, n'ont pas bougé.
L'indentation du rendu en particulier **ne coûte plus rien**, et son compteur vaut 0 **parce que ces
deux commits de compaction ont retiré l'indentation du rendu** — ce n'est pas un effet de
l'attestation Docker : le rejeu mesure les mêmes octets, dans le même couloir, avant comme après. Le
compteur reste publié pour que le jour où un rendu indenté reviendrait se voie au lieu de
disparaître, et H reste une mesure de rendu, jamais une décision : aucune variante n'est retenue ici,
c'est #131.

Ce que H retirerait n'est plus de deux ordres. Il ne reste que les commentaires, 504 caractères —
soit **1,8 % du prompt**, à comparer aux 16 000 caractères de code que le même budget charge par
session. C'est ce qui fait du non-rendu des commentaires le seul allègement que ce harnais sait
encore rendre exactement.

En rendant seulement les sessions entrées depuis le dernier cycle, le total tombe à 25 149
caractères. Cette simulation H retire aussi leurs prédécesseurs comme contexte.

**I — sous-groupe de déclarations.** Au premier dépassement de lecture complète, conserver
la charge des observations antérieures et les frais de chemins, commentaires et refs. Comparer
le groupe entier, la première déclaration qui tient et le premier groupe fermé d’au moins deux
déclarations liées par appel direct observé. Seuls les appels Python par nom simple dans le même
fichier sont reconnus. Une projection de couples ref et nom qualifié vérifiés ne crée aucune
preuve. Elle ne modifie aucun digest. Les lectures partielles restent atomiques.

| mesure (I) | valeur |
| --- | ---: |
| statut | `projection` |
| observations écartées par le plafond (A) | 1 |
| dont lectures complètes | 1 |
| déclarations qu'elles portent | 1 |
| extraits écartés (car.) | 74 |
| volume récupérable | 0 |

Sur `s4`, il reste 24 caractères, insuffisants même pour `later`. Dans le test
`test_I_keeps_a_closed_observed_pair_and_refuses_an_oversize_pair`, le témoin garde
`a` seul et perd sa dépendance. I garde `a` et `b` du même ref alors que le groupe
entier dépasse. Le second cas ne peut garder le couple `c` et `huge` et perd sa seule relation.

## Le corpus attesté n'est pas là

Le manifeste est dans git, ses traces non (#129 AC4). Le diagnostic Docker avec
`--manifest docs/benchmark/vibe-20261206/manifest.json` seul et `--out /tmp/absence`
renvoie le code de sortie **1** et indique
`28 of 28 attested transcripts and 28 of 28 attempt roots are missing`.
Le manifeste Calculator indique une cadence de 5. Les lignes historiques sont des tâches,
sans équivalence présumée avec une conversation native. Un index de capture manquant, vide
ou non attesté empêche aussi une comparaison Vibe.

Le document écrit alors ne contient **aucun** chiffre A–G : `cycles: []`, `totals: {}`,
`cold_start: null`, `later: null`, `recurrence_marginal: null`, `guard: {}`, `examples: []`,
`slimming: null`, `symbolic_split: null`. Le compteur de présence, lui, est mesuré et publié :
28 tentatives attestées, 0 transcription présente, 28 manquantes, 0 racine présente, 28 manquantes.
Ces 28 tentatives sont celles du run `replay-20261206` (21 tâches, 4 ticks de proposeur,
0 candidat) ; le corpus est mono-fichier et **explicitement non représentatif** de la valeur de
Code Memory ([`vibe-20261206/README.md`](../vibe-20261206/README.md)).

Aucun chiffre A–G de cette page ne porte donc sur un dépôt réel : la seule chose que le corpus
attesté établit ici est son absence.

## Reproduire

Deux étapes, et une seule a le droit de toucher au réseau : **la construction** de l'image depuis le
`Dockerfile` suivi, et **le rejeu**, qui ne le peut pas.

```bash
# le réseau est nécessaire ici : l'image installe pytest et les analyseurs épinglés
docker build -t te-188-symbolic experiments/docker/symbolic-variants
```

Construite le **16 décembre 2026**, cette image porte l'ID
`sha256:b766dd5b0b069d8db06d602c9b59f1e500b60b55deacd49f19bbb2f6e9835b27`, l'index de manifeste que
Docker imprime ; ses attestations de construction ne sont pas stables d'une construction à l'autre,
alors que sa configuration — `sha256:ac1fce278458d784af5c2758d631e0ed5692e40afaa747411775eaa3187207ae`
— est identique d'une construction à l'autre, et c'est donc elle qu'un lecteur compare. Le rejeu,
lui, tourne sous `--network none`, et c'est ce couloir que le document atteste et que le test de
reproduction exige octet pour octet.

Le `--publish` écrit dans un répertoire de travail et non dans l'arbre, monté en lecture seule : un
fichier écrit depuis le conteneur y appartiendrait à root, donc la seule écriture de l'hôte est la
copie du résultat dans le paquet.

```bash
out=$(mktemp -d) && private=$(mktemp -d)
docker run --rm --network none --tmpfs /tmp -v "$PWD:/repo:ro" -w /repo \
  -v "$out:/out" -v "$private:/private" te-188-symbolic \
  python experiments/scripts/replay_digest_variants.py --publish /out \
  --fixtures experiments/tests/fixtures/digest-variants-cycles.json \
  --manifest docs/benchmark/vibe-20261206/manifest.json --archive /private/run1
cp "$out/report.json" docs/benchmark/digest-variants-130/report.json
```

Les trois modules, dans le conteneur et sous `--network none`, le **16 décembre 2026** :

```bash
docker run --rm --network none --tmpfs /tmp -v "$PWD:/repo:ro" -w /repo te-188-symbolic \
  python -m pytest -p no:cacheprovider -o addopts='' -q \
  experiments/tests/test_replay_digest_variants.py \
  experiments/tests/test_digest_variants_report.py \
  experiments/tests/test_replay_comment_budget.py
```

Les trois y passent le **16 décembre 2026**, et ils passent aussi sur l'hôte : c'est le même code, et
l'hôte exerce l'autre couloir de l'attestation (`lane: host`, compteur de routes `null` avec son
motif). C'est ce que « rejouer et attester les validations sous Docker » demande : la validation qui
compte est celle du conteneur, pas celle qui l'affirme.

`--publish` est l'unique producteur du JSON, et il écrit son propre bloc `environment` : la commande
ci-dessus atteste `lane: container`, `/.dockerenv`, `0` route et l'interpréteur du conteneur, et
c'est le même run qui écrit tous les chiffres. Relancer `--publish` sur l'hôte produit le même
fichier à ce bloc près — `lane: host`, routes `null` avec motif : le test de reproduction compare
alors tout le reste octet par octet, `environment` retiré des deux fichiers plutôt que re-sérialisé,
et épingle séparément l'attestation de conteneur, et exige l’égalité du fichier entier quand les observations correspondent au rapport.
Dans tout autre conteneur, il vérifie aussi le bloc produit contre les observations locales. Aucune option ne permet de déclarer un couloir ; le marqueur, l'interpréteur et la
table de routage sont mesurés. Les empreintes SHA-256 normalisent CRLF vers LF. La fixture donne
`7e2072a4a74301ef941a49bf7148a2a5b208166feb5004f4819fa76d44dc3d5e` et le manifeste
`8be6fb63ef2f5ad47fd0804143209123c1dee18e2a9558c0dfb732c9ab28d7b9`. Les prompts et états exacts,
la réponse historique éventuelle et `costs.json` restent hors git.

## Coût local et recommandation

Une passe CPU par variante dans l’ordre A–G, lecture, sélection, rendu et compteurs du fold inclus.
A supporte le premier chargement du parseur. La taille est le maximum des états du digest
sérialisés en JSON compact UTF-8. Les durées varient et restent hors du JSON reproductible.

| variante | CPU (ms) | pic (octets) |
| --- | ---: | ---: |
| A | 110,66 | 18 333 |
| B | 44,49 | 2 626 |
| C | 44,90 | 18 333 |
| D | 41,76 | 18 333 |
| E | 43,70 | 18 333 |
| F | 42,33 | 2 626 |
| G | 46,85 | 18 333 |

**Garder A.** Le seul gain de B et F répète une déclaration déjà visible et aucune admission
ne permet d’en établir la valeur. Privilégier les traces attestées de la référence inchangée
#160 sur les 277 tâches TE, harnais historique #154/#136 sans plugin, une conversation par tâche,
cadence 5. Toute collecte distincte exige un périmètre et un accord budgétaire propres.
Aucun nombre de ticks, relance ni prélèvement sur le budget #120 n’est prévu. Le choix reste humain.
