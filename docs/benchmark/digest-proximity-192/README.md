# Proximité intrasession : cinq cycles déclarés, aucune trace attestée (#192)

> **Exploration hors produit, 15 décembre 2026.** Aucun changement de comportement, aucun appel
> modèle, aucun stockage, aucun graphe, aucune infrastructure de mesure. Les artefacts attestés
> #217/#219 ne sont **pas** sur cette machine : la fixture ci-dessous est synthétique et
> **rien n'a été validé sur des traces réelles**.

Le corps du ticket #192 clôt la moitié **intersessions** avec un calcul reproductible ; il ne la
rouvre pas ici. Cette page porte la seule moitié actionnable, la **proximité dans une même
session**, et uniquement elle : une variante de sélection, ses tests, un prototype minimal hors
produit, un exemple avant/après et une recommandation. #130 reste propriétaire du rapport de
sélection global : J n'y est jamais projeté, et aucune de ses figures de sélection n'a bougé.
Son document a en revanche été **republié** en #220, parce que le texte du prompt a changé :
l'instruction de qualification des symboles ajoute **448 caractères par rendu**, mesurés, ce qui
porte son prompt total de 31 179 à 33 419 caractères et sa section `instructions` de 18 400 à
20 640. Ses compteurs de sélection — observations, refs, symboles, extraits, charge du plafond —
sont, eux, identiques.

## Où le calcul se branche

Un seul chemin de rejeu : [`replay_digest_variants.py`](../../../experiments/scripts/replay_digest_variants.py)
déjà livré par #130. La variante **J** s'installe par le **même seam** que les variantes A–G —
`digest._retain` remplacé le temps d'un `absorb`, restauré dans un `finally` — et passe par la même
fonction de sélection pure (`retained`) et le même `_retain` du produit. Elle ne consolide rien,
n'invente aucune unité, n'édite aucun extrait et ne dépasse aucun plafond : elle **réordonne** les
observations consolidées d'une session, et le plafond de 16 000 caractères décide.

Conséquence directe, et c'est la ligne que le ticket trace : **une session qui tient dans le
plafond est rendue exactement comme le témoin**, ordre et prompt identiques. Un regroupement de
présentation à observations identiques n'est pas ce que fait cette variante ; elle ne réordonne que
pour **sélectionner quand le plafond est dépassé**, comme A–G.

## La distance

`1/(1+d)`, où `d` compte les **événements de lecture** entre deux lectures d'une même session. Aucun
seuil produit, aucun τ : la fenêtre locale est celle de la primitive réutilisée telle quelle,
`audit_reuse.proximity` (#209) — distance minimale par paire non ordonnée et par session, une
répétition ou un réessai compté au plus une fois. Importée, jamais réécrite.

Trois règles rendent la mesure honnête sur ce que les traces attestent :

- **Un item par événement de lecture**, jamais un par unité consolidée ni un par symbole : plusieurs
  déclarations renvoyées par un même résultat partagent une position, donc la distance entre elles
  vaut 0 et aucun chiffre ici ne les ordonne. L'ordre à l'intérieur d'un résultat n'est pas démontré,
  il n'est donc pas inventé. La position vient des **refs** de la fenêtre (série d'appels, puis rang
  de la lecture dans cette série), que la consolidation conserve : le texte est dédupliqué, la
  chronologie ne l'est pas. Sur `A B C A D`, la seconde lecture de `A` est un événement à part, donc
  `A` et `D` sont à un événement l'un de l'autre et s'apparient à 1/2, alors que l'ordre consolidé
  les sépare de trois unités.
- **Une session, un ordre de lecture** : une lecture qui ferme une session ne s'apparie jamais avec
  celle qui ouvre la suivante.
- **Des paires seulement** : deux paires proches ne font pas un groupe de trois. Aucune fermeture
  transitive, aucune relation fonctionnelle déduite, aucune preuve : admission et citations
  symboliques restent celles du produit. Deux lectures d'une **même version** d'un même chemin sont
  écartées — une répétition compte une fois par événement, c'est un fichier exploré une fois, et deux
  événements d'une même unité ne s'apparient jamais entre eux. Une relecture à **nouvelle empreinte**
  est une autre identité, donc elle s'apparie. Pour une paire d'unités, c'est la **distance minimale**
  observée entre leurs événements qui est retenue, et la paire ne contribue qu'une fois.

## Les cinq cycles déclarés, et les trois ordres comparés

Fixture : [`digest-proximity-192-cycles.json`](../../../experiments/tests/fixtures/digest-proximity-192-cycles.json),
écrite **depuis** ce document par `materialise` — aucun agent n'a produit ces transcriptions.
Fenêtre 8 sessions, plafond 16 000 caractères par session.

Trois ordres sont repliés sur **les mêmes observations consolidées** : A, la chronologie du produit ;
**C**, le regroupement par commentaires que #130 mesure déjà ; et **J**, la proximité de cette page.
C n'est pas réécrit ici : c'est `_by_groups`, un commentaire définit un groupe.

| cycle | cas | paires | A (témoin) obs / sym. / extraits | C obs / sym. / extraits | J obs / sym. / extraits | prompt A → C → J |
| --- | --- | ---: | --- | --- | --- | --- |
| `close-cluster` | A/B/C lues à la suite, D lue loin, commentaire sur A | 3 | 2 / 1 / 15 926 | 2 / 1 / 15 926 | 3 / **3** / 77 | 4 693 → 4 693 → 4 892 |
| `grouped-result` | un résultat expose trois déclarations, déplacées ensemble | 1 | 1 / 0 / 15 900 | 1 / 0 / 15 900 | 2 / **4** / 100 | 4 404 → 4 404 → 4 680 |
| `no-signal` | deux lectures déclarantes séparées de trois événements | 0 | 4 / 2 / 253 | 4 / 2 / 253 | 4 / 2 / 253 | 4 892 → 4 892 → 4 892 |
| `fits-the-cap` | une session qui tient dans le plafond | 5 | 6 / 4 / 301 | 6 / 4 / 301 | 6 / 4 / 301 | 5 215 → 5 215 → 5 215 |
| `comment-group` | un commentaire joint deux lectures d'une même série d'appels | 3 | 2 / 1 / 15 966 | 2 / 2 / 52 | 3 / **3** / 77 | 4 581 → 4 752 → 4 921 |
| **total** | 5 cycles, 27 observations consolidées | **12** | 15 / 8 / 48 346 | 15 / 9 / 32 432 | 18 / **16** / 808 | 23 785 → 23 956 → 24 600 |

> **Re-mesure hors ligne (17 décembre 2026).** Les volumes de prompt et les sections `comments`
> ont été recalculés après `1e2170f` et `65fd9ba` (compaction du distiller) ; les anciennes
> valeurs ne reproduisaient déjà plus avec le code de HEAD. Les observations, refs, symboles,
> extraits et sélections sont inchangés. Aucun modèle ni réseau n'a été utilisé.

Gagné par J sur A : 6 observations, 6 refs, 8 symboles, 202 caractères d'extraits — dont `c.py`,
que le commentaire de `comment-group` nommait aussi. Perdu : 3 observations, 3 refs, **0
symbole**, 47 740 caractères d'extraits, les trois lectures de remplissage qui ne déclarent rien.

## L'apport des commentaires, mesuré à part

Le ticket demande de comparer chronologie, groupes par commentaire et proximité locale **et de
tester l'apport des commentaires séparément**. Sur ces cinq cycles, cet apport est un chiffre et
non une phrase :

| mesure | valeur |
| --- | ---: |
| cycles où un commentaire joint au moins deux lectures | 1 sur 5 (le groupe `a.py` + `c.py` de `comment-group`, taille 2) |
| lectures portant un commentaire | 2 |
| refs récupérées par C seul (groupes de commentaires) | 1 (`s0/0.2`) |
| refs récupérées par J (proximité) | 6 |
| dont refs que les deux ordres récupèrent | 1 |
| dont refs que seule la proximité récupère | 5 |
| dont refs que seul le regroupement par commentaires récupère | 0 |
| cycles où C et J retiennent des refs différentes | 3 sur 5 |
| section `comments` du prompt rendu, par ordre (A / C / J) | 817 / 958 / 958 caractères |

Deux choses en sortent, et une seule est un argument. La première est un fait du corpus : un
commentaire qui ne suit **qu'une** lecture ne forme pas de groupe (`grouped` exige deux lectures),
donc C est le témoin sur quatre cycles sur cinq, et son gain vient du seul cycle où le commentaire
couvre une série de deux lectures. La seconde est un constat sur les douze paires : là où un groupe
existe, la proximité retrouve la lecture que le commentaire nommait (`s0/0.2`) **et** une lecture
que le commentaire ne mentionne pas (`s0/0.3`, `b.py`) — elle ne se substitue pas au commentaire,
elle sélectionne plus large. Aucun mérite n'est attaché à ce « plus large » : un commentaire dit ce
que l'agent a écrit, jamais ce que le code fait.

## Exemple avant/après — `close-cluster`

Neuf lectures, dans cet ordre : `bulk.py` (15 900 caractères, aucune déclaration), `a.py`
(`alpha`, commentaire « the alpha read »), `b.py` (`beta`), `c.py` (`gamma`), deux lectures de
remplissage, `d.py` (`delta`), deux lectures de remplissage.

| | lectures retenues | symboles citables | prompt |
| --- | --- | ---: | ---: |
| **A — chronologie** | `bulk.py`, `a.py` (la suivante ne tient plus) | 1 | 4 693 car. |
| **C — groupes de commentaires** | identique à A : un commentaire sur une seule lecture ne fait pas de groupe | 1 | 4 693 car. |
| **J — proximité** | `b.py`, `a.py`, `c.py` (le groupe), `bulk.py` ne tient plus | 3 | 4 892 car. |

`d.py` reste dehors dans les trois cas : à trois événements de `c.py`, elle n'a aucune paire, donc
aucun poids. Le commentaire écrit après la lecture de `a.py` suit cette lecture dans le rendu et
n'y apparaît **qu'une fois** ; aucune ref n'est dupliquée, aucun extrait n'est réécrit.

## Exemple des trois ordres — `comment-group`

Quatre lectures : `slab.py` (15 940 caractères, aucune déclaration), puis une série d'appels qui
rend `a.py` (`alpha`) et `c.py` (`gamma`) — le commentaire « the alpha and gamma path » la suit —,
puis `b.py` (`beta`), à un événement de `c.py`.

| | lectures retenues | symboles citables | prompt |
| --- | --- | ---: | ---: |
| **A — chronologie** | `slab.py`, `a.py` (la suivante ne tient plus) | 1 | 4 581 car. |
| **C — groupes de commentaires** | `a.py`, `c.py` (le groupe que le commentaire nomme, `slab.py` ne tient plus) | 2 | 4 752 car. |
| **J — proximité** | `c.py`, `a.py`, `b.py` (le voisinage, `slab.py` ne tient plus) | 3 | 4 921 car. |

## Ce que ces chiffres disent — et ce qu'ils ne disent pas

Ils disent qu'à budget, fenêtre et plafond identiques, sur ces cinq sessions **déclarées**, un ordre
par proximité retient davantage de déclarations citables que le préfixe chronologique, au prix d'un
prompt **plus long** de 815 caractères (23 785 → 24 600) et de trois observations retenues en plus,
mais d'aucun symbole perdu. Le groupe de commentaires, lui, coûte 171 caractères de prompt pour une
observation et un symbole de plus, sur le seul cycle où il existe. Le volume d'extraits présenté
s'effondre (48 346 → 808 caractères) simplement parce que les lectures écartées sont des fichiers de
remplissage sans déclaration : c'est un artefact du corpus déclaré, pas un argument.

Ils ne disent rien d'une **économie de tokens**, d'une meilleure Code Memory, ni d'une génération :
aucune proposition, admission ni livraison n'a été produite, aucune refus n'a été demandé à un
modèle, et aucun compte de tokens n'existe dans ce rejeu. Une proximité n'est jamais une preuve de
relation fonctionnelle. La fenêtre de la primitive vaut 2 : au-delà de deux événements, la variante
ne mesure **rien** — une lecture éloignée ne pèse pas moins, elle ne pèse pas du tout. Enfin un
corpus réel comporte des sessions longues où presque toute lecture a un voisin : le signal y sera
plus rare et plus bruité que sur ces cinq cas.

## Commandes de reproduction

```bash
# les cinq cycles déclarés, dans le seul chemin de rejeu (aucun appel modèle, aucun réseau)
python experiments/scripts/replay_digest_variants.py \
    --fixtures experiments/tests/fixtures/digest-proximity-192-cycles.json --out /tmp/replay-192

# les mêmes chiffres, vérifiés : le test les fige, la page ne peut pas dériver seule
python -m pytest experiments/tests/test_digest_proximity_192.py -q
```

## Recommandation

- **Aucun changement produit maintenant.** Pas de branchement dans `tokeneconomizer/`, pas de
  stockage, pas de graphe, pas de seuil. La variante reste dans le rejeu.
- **Un A/B borné est le seul essai qui pourrait trancher** : digest groupé contre témoin
  chronologique, **prompt identique**, même fenêtre et même plafond, cadence inchangée, sur des
  traces attestées, en mesurant les lectures évitées et le taux de résolution des citations. L'A/B
  multisymbole de #132 reste un essai distinct : ne pas changer le prompt et le regroupement dans le
  même essai.
- **Ne rien conclure avant cet essai.** Les chiffres ci-dessus sont synthétiques ; les artefacts
  attestés #217/#219 sont absents de cette machine, et le corpus #160 également.

## Ce qui n'a pas pu être vérifié ici

- Aucune trace réelle : la fixture est déclarée, pas enregistrée.
- Aucune génération, donc aucun effet sémantique, ni sur les lectures évitées ni sur la résolution.
- Le rapport publié de #130 a été **republié** : il ne contient aucune figure de J, mais son
  prompt porte désormais l'instruction de qualification des symboles de #220, donc ses volumes de
  prompt ont bougé de +448 caractères par rendu et ses tests de pin exigent les nouveaux octets.
  Ses figures de sélection, elles, sont celles d'avant.
