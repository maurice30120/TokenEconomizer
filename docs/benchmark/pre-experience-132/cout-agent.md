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
