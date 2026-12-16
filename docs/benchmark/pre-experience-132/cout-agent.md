# Coût de Code Memory sur Pluggy, 16 décembre 2026

Sondage distinct de la réparation de #132. La mesure principale est le coût estimé
par réponse correcte. Chaque ligne utilise les compteurs de l’export Vibe pour
`deepseek-v4-1-flash-1017`. Entrée fraîche = entrée totale moins entrée en cache.
Les tarifs de référence du [projet](../../../tokeneconomizer/api_pricing.py) du 6 décembre
donnent (0,30 × fraîche + 0,007 × cache + 1,20 × sortie) / 1 000 000 en USD.
Le champ de coût du CLI est à zéro faute de prix configuré. Ces estimations ne sont
pas une facture. Aucun coût de fabrication n’est inclus dans les diagnostics.

## Diagnostic en lecture seule

Deux fichiers de Pluggy à 93de545, `_impl.py` et `_decorators.py`, dans un répertoire
isolé. Nouvelle session Vibe pour chaque réponse, approbation intelligente, huit tours
et 90 000 tokens maximum. Le message utilisateur contient « Only use read_file if needed.
No shell or other tools. », puis le bloc de sélection éventuel, puis la question suivante.

> Diagnose this checkout on CPython. For a staticmethod Plugin.on_model(cls, arg, debug=False), what exact argnames and kwargnames will HookImpl store, and why? Relevant files are _impl.py and _decorators.py. Answer in at most 60 words.

Carte manuelle admise sur les deux déclarations par le produit, livrée dans le
message initial, hors du canal de production après appel d’outil.

> HookImpl.__init__ takes argnames and kwargnames from varnames. It splits trailing defaults into kwargnames, then drops the first required name for a bound callable or when the qualname after the last <locals>. contains a dot and the name is self or cls on CPython.

| Ordre | Variante | Fraîche | Cache | Sortie | USD estimés |
|---|---|---:|---:|---:|---:|
| 1 | Sans carte | 4847 | 33152 | 554 | 0,002350964 |
| 2 | Carte seule | 5168 | 41728 | 679 | 0,002657296 |
| 3 | Carte et note « Reuse unless details are missing, code changes or evidence conflicts. » | 4897 | 33408 | 631 | 0,002460156 |
| 4 | Carte et note finale « skip redundant reads » | 9423 | 38528 | 817 | 0,004076996 |
| 5 | Sans carte | 4899 | 33536 | 1354 | 0,003329252 |
| 6 | Sans carte | 5734 | 28800 | 3135 | 0,005683800 |
| 7 | Carte et note finale | 4774 | 33920 | 691 | 0,002498840 |

Les sept réponses donnent les deux tuples attendus, vérifiés en instanciant
`HookImpl` sur la base de Pluggy, `('arg',)` et `('debug',)`. Toutes ont lu les deux
fichiers. Les lignes 2 et 4 comportent en plus une tentative de shell refusée.
Seuls les tuples et le mécanisme de suppression de cls sont évalués.

Sur les lignes 4 à 7, les deux diagnostics avec carte coûtent ensemble 0,006575836 USD,
contre 0,009013052 sans carte (−27 %). La sortie passe de 4489 à 1508 tokens, l’entrée
fraîche monte de 10633 à 14197. Le premier couple est défavorable à la carte.
Une seule question, un cache partagé et une forte variance empêchent de conclure à
une économie reproductible ou d’isoler l’effet de la note. Deux essais préliminaires
sans réponse ont atteint cinq tours après des refus d’outils (0,004540544 USD cumulés).

## Deux questions supplémentaires, avec et sans note

Même modèle, mêmes limites et même préfixe de lecture seule. Le répertoire partagé
contient uniquement `_caller.py`, `_execution.py` et `_result.py` de la même base.
Chaque fichier a été observé séparément. Les deux cartes manuelles sont admises puis
sélectionnées par Code Memory. A omet le bloc, B garde l’en-tête et le texte cité,
C ajoute la note de 0e38321. Chaque session reçoit une seule question, avec une
limite demandée de 60 mots. L’ordre des variantes est inversé entre les questions.

### X — ordre des hooks

> In this checkout (_caller.py, _execution.py), ordinary non-wrapper implementations stored in order A,B,C return 7,0,None respectively. For firstresult true and false, give the invocation order and exact return value via the normal executor. Explain briefly.

Carte commune à B et C

> HookCaller.__call__ passes the spec firstresult flag (default false) to the executor. For ordinary implementations _multicall walks the stored list in reverse, skips None and stops at the first non-None value in firstresult mode, otherwise collecting all non-None values in order.

Vérification par exécution de `_multicall` avec trois fonctions qui enregistrent leur
invocation. Avec `firstresult=True`, C puis B donnent 0. Avec `False`, C puis B puis A
donnent [0, 7]. La réponse A annonce C, B, A même pour True puis dit que A ne tourne
jamais dans ce cas. B donne les deux bonnes séquences détaillées après une introduction
ambiguë sur le parcours des trois fonctions. C donne les deux séquences sans ambiguïté.

### Y — exception remplacée

> In this checkout (_result.py), a Result holds a ValueError and its traceback. After force_result(False) what happens on two consecutive get_result() calls, and what happens to the exception and stored traceback? Explain briefly.

Carte commune à B et C

> Result.force_result replaces the stored value and clears both exception and traceback. Result.get_result returns the stored value when the exception is None, otherwise raises it with the stored traceback.

Les trois réponses concordent avec l’exécution de `Result.from_call` sur une fonction
qui lève ValueError, suivie de `force_result(False)`. Les deux appels renvoient False.
Les champs de l’exception et de la trace valent None.

### Coûts des sessions dans l’ordre d’exécution

| Cas | Variante | Fraîche | Cache | Sortie | USD estimés |
|---|---|---:|---:|---:|---:|
| X | A | 12271 | 17536 | 841 | 0,004813252 |
| Y | C | 1213 | 16128 | 354 | 0,000901596 |
| X | B | 10590 | 32128 | 953 | 0,004545496 |
| Y | B | 1286 | 24192 | 304 | 0,000919944 |
| X | C | 5471 | 36480 | 1185 | 0,003318660 |
| Y | A | 5687 | 27904 | 351 | 0,002322628 |

Les coûts bruts incluent la réponse contradictoire et la tentative de shell refusée
sur Y-A. Les six sessions ont relu toutes les sources pertinentes. Seule Y-C évite le
listing du répertoire.

| Variante | Fraîche | Cache | Sortie | USD estimés | USD si toute entrée était fraîche |
|---|---:|---:|---:|---:|---:|
| A | 17958 | 45440 | 1192 | 0,007135880 | 0,020449800 |
| B | 11876 | 56320 | 1257 | 0,005465440 | 0,021967200 |
| C | 6684 | 52608 | 1539 | 0,004220256 | 0,019634400 |

C coûte 40,9 % de moins que A et 22,8 % de moins que B sur ces deux questions.
À entrée entièrement fraîche, l’écart entre C et A tombe à 4,0 %. Le dernier calcul
conserve les mêmes volumes et change uniquement le tarif. L’état du cache partagé
n’est pas contrôlé. Un passage par combinaison ne sépare pas l’effet de la note de la
variabilité du modèle et du cache. Les diagnostics ne mesurent ni une réparation
complète ni la livraison après appel d’outil.
