# Rétrospective des essais Knowledge sur Vibe

7 décembre 2026 · Vibe 3.2.1, DeepSeek V4.1 Flash · TokenEconomizer `8f8aa3b`

## Ce que les parcours ont montré

Dans les trois paires où des cartes ont été livrées (T2, T3 et T5), Vibe a lu les mêmes
fichiers dans les deux bras. Les prompts imposaient ces lectures. Le bilan en tokens
des sessions principales monte légèrement, avant même le coût de création des cartes.
Le bras Knowledge est passé en second et a reçu davantage de tokens depuis le cache.
Cela rend son coût API estimé plus bas sur ces paires et empêche d'attribuer cet écart
aux cartes.

Sur Vibe, une carte arrive après le résultat de l'appel qui nomme son fichier ou son
symbole. À sa réponse suivante, le modèle peut disposer d'assez d'information pour éviter
une autre lecture, limiter son étendue ou écourter une recherche. Les parcours imposés
étaient favorables à la livraison et
laissaient peu de place à ces économies. L'essai Pi cité dans l'ADR 0002 avait favorisé
la livraison après l'appel parmi les variantes d'injection comparées. Le cas où nous
avons déjà vu du travail évité mérite d'être reproduit avec le même agent, la même tâche
et le même stock si ces éléments sont encore disponibles.
[Livraison](../../tokeneconomizer/knowledge/README.md#when-knowledge-is-injected) ·
[Essai Pi](../adr/0002-knowledge-only-where-a-mention-names-it.md)

## Priorités pour obtenir un gain

1. **Mesurer le travail évité avec le stock actuel.** Partir d'un appel utile et peu
   coûteux qui nomme un fichier couvert. Laisser Vibe décider des lectures suivantes.
   Par exemple, lui faire ouvrir une courte plage de `stage.py` via `read_file`, puis
   lui demander pourquoi un appel qui nomme un fichier peut déclencher une carte de
   symbole. La grille de correction exige la distinction fichier/symbole et la règle
   d'éligibilité. Vérifier si la carte permet d'éviter l'ouverture du fichier entier.
   Le premier résultat doit réussir et nommer le fichier dans les deux bras. Vibe exige
   une lecture complète pour **apprendre** une carte. Une lecture courte peut déclencher
   la **livraison** d'une carte déjà prouvée.
   [Lecture Vibe](../../tokeneconomizer/knowledge/observation.py) ·
   [Déclencheur](../../tokeneconomizer/knowledge/mentions.py)

2. **Apprendre des relations qui donnent la suite du parcours.** Les huit cartes ont des
   preuves valides dans le checkout inspecté. Chaque carte reste dans un seul fichier et
   celles sur `Knowledge.named` et `Knowledge.nameable` répètent en partie la même règle.
   Une preuve valide ancre la carte dans le code cité. Pour rapporter des tokens, la phrase
   injectée doit répondre à une question probable ou dire où regarder ensuite. Exemple
   à essayer demain avec les preuves de chaque source utilisée : « `fold_knowledge`
   transmet les racines attestées. Pour Vibe, `_vibe_reads` utilise `Scope.origin` avant
   de construire la preuve. Un chemin réel hors de ces racines ou dans un checkout
   imbriqué non attesté ne produit pas de preuve. » Une lecture courte de `fold.py`
   peut alors suffire à orienter le diagnostic. Comparer cette carte à une carte actuelle
   sur la même tâche et vérifier quelles lectures elle remplace.
   [Inventaire](../KNOWLEDGE_INVENTORY.md) ·
   [Pliage](../../tokeneconomizer/knowledge/fold.py) ·
   [Racines attestées](../../tokeneconomizer/knowledge/provenance.py)

3. **Réduire le coût de création après avoir vu un gain à la réutilisation.** Les appels
   du proposeur se paient aussi lorsqu'ils n'admettent rien. Si le stock chaud fait
   économiser des tokens, rejouer hors ligne une sélection du digest qui privilégie les
   observations récurrentes et nouvelles depuis le dernier cycle. Mesurer les caractères
   présentés et les sources cibles encore citables. Les preuves et critères d'admission
   restent ceux du produit. Un cycle sans nouvelle source utile pourrait alors éviter
   l'appel au modèle. Cette piste existe déjà comme option étudiée dans l'ADR 0003.
   [Sélection envisagée](../adr/0003-proposer-sees-only-recurrent-new-code.md)

## Protocole pour la reprise

1. **Préparer le contrôle local.** Reprendre les tâches où le même besoin revient sur
   plusieurs sessions. Fixer le checkout, le modèle, le niveau de raisonnement, les
   outils disponibles et la grille de correction. Réutiliser le harnais Vibe sur
   localhost pour vérifier la livraison et le profil de lecture avant de consommer
   des appels payants. Dans l'essai, un refus d'outil a été suivi de lectures répétées
   avant un arrêt. Consigner ce type d'essai à part et compter ses tokens dans la
   dépense totale. Le plafond de tokens de Vibe a été franchi sur cette tentative.
   Réserver une marge pour le dernier appel et suivre le budget avec les exports,
   y compris les appels du proposeur. `cost_usd` à zéro dans Vibe ne permet pas de
   suivre une dépense API. [Harnais](../../plugin/vibe/README.md)

2. **Comparer des sessions fraîches avec et sans livraison.** Pour le bras Knowledge,
   restaurer une copie du même stock prouvé avant chaque essai et couper les appels du
   proposeur avec `TE_VIBE_SIDECALL=0`. Isoler l'état des deux bras avec
   `TOKENECONOMIZER_HOME`. Alterner l'ordre A/B et B/A pour réduire le biais de cache
   et répéter les mêmes tâches. Garder les autres mécanismes désactivés dans les deux
   bras. Capturer l'appel qui déclenche la carte, les lectures et leurs tailles après
   cet appel et le résultat corrigé à l'aveugle. Le journal des injections atteste la
   livraison. Les effets des outils dans l'export natif attestent les lectures. Une
   lecture en moins avec le même résultat est le premier signal à chercher.
   [Journal natif](../../tokeneconomizer/trace/vibe.py)

3. **Calculer le bilan à qualité égale.** Comparer le total de tokens de sessions
   appariées, puis soustraire l'ensemble des tokens de création et de rafraîchissement
   du stock au gain observé. Les cartes livrées sont déjà dans le contexte compté par
   les sessions. Garder leur taille estimée comme diagnostic. Présenter à part le
   coût API de référence avec le détail du cache, ainsi que les essais ratés. Un gain
   moyen positif par réutilisation permet d'estimer le nombre de réutilisations
   nécessaires pour couvrir le coût de création. Le critère de passage est un travail
   évité sur plusieurs paires comparables et un gain net sur la série, à résultat égal.

## Rejeu du digest

Le rejeu hors ligne mesure la sélection des observations et l'admission. Dans la version
`56355a6`, le rapport calcule `over_budget` sur les observations **après** `_retain`, donc
le total examiné est déjà plafonné. Les exports Vibe `knowledge/t1` et `knowledge/t2-after`
reproduisent ce défaut avec le checkout encore présent. Les observations dépassent le
plafond de 16 000 caractères avant la coupe, puis `over_budget` reste faux. Remplacer le
contrôle par une mesure après consolidation et avant `_retain`. Faire passer deux cas
hors ligne dans le rapport : une session qui tient et une qui perd une observation. Pour
le rejeu d'admission Web-Bench, garder les racines originales avec `TE_KEEP_WORKSPACES=1`.
[Rapport du rejeu](https://github.com/maurice30120/TokenEconomizer/commit/56355a6) ·
[Coupe du digest](../../tokeneconomizer/knowledge/digest.py) ·
[Conservation des racines](../../experiments/README.md#knowledge-on-the-historical-benchmark-ticket-29)

Les exports locaux de l'essai sont dans `te-vibe-rough-20261207/` sous le dossier
temporaire. Pour T2, T3 et T5 après livraison, les contrôles sont `baseline/t2-low`,
`baseline/t3` et `baseline/t5-readfile`. Les bras livrés sont `knowledge/t2-after`,
`knowledge/t3-after` et `knowledge/t5-after`. Le premier cycle est dans `*/t1` et les
appels du proposeur dans `optimizer/`.
