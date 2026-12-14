# Captures Vibe et Code Memory (#203)

## Ce que les traces permettent de conclure

Les archives brutes du [run #199](run-199.md) étaient introuvables sur cet hôte.
Le fold supprime le magasin après succès. La table publiée permet de compter les
refus, sans retrouver le sort de chaque appel. Sur les huit tâches avec des
`capture-missing`, cinq cumulent exactement 12 refus de chemin, texte ou
langage et les trois autres en cumulent 11. Le plafond de 12 est une piste vérifiable, sans attribution individuelle
des 180 absences ni des 71 chemins. Une absence peut aussi venir d'un hook
silencieux, d'un dépassement de capacité ou d'un identifiant sans correspondance.

## Reproduction gratuite

Vibe 3.2.1 sous Docker, image Django 11066, bras `code-memory-only`, relais
historique #154, plugin absent. Pour reproduire avec le fournisseur scripté
#159, sélectionner la position 8 de Django en développement et faire répondre
`vibe_swebench_probe.py` par les appels bash ci-dessous puis un arrêt.
Les résultats viennent du shell. Le proposeur ne tourne pas dans cette tâche.

* `call_probe` exécute `cat /testbed/django/__init__.py`, puis `call_read`
  exécute `cat django/__init__.py`. Avant correction, l'index de la tentative
  porte `unattested-path` pour le premier et une capture de `setup` pour le second.
  Le fold retrouve ces identifiants. Le relais traduit les champs de chemin,
  mais le chemin inclus dans la commande restait celui du conteneur.
* Avec la traduction active, précéder ces lectures de 13 appels distincts
  `call_g0` à `call_g12` à `grep -n setup django/__init__.py`. Les numéros de
  ligne empêchent la comparaison exacte. Avec la limite initiale, 12 refus
  `text-not-in-file` persistent et le treizième devient `capture-missing`.
  Après correction, 13 refus nommés, zéro absence, deux captures, une
  observation dédupliquée et une unité conservée dans le digest.

Le harnais fournit la racine du conteneur attestée pour la tentative. Seuls
les indices de chemin sous cette racine sont traduits au moment de la capture.
Le texte, les identifiants et les empreintes restent intacts. Le contrôle
d'origine rejette toujours les liens sortants. La copie du harnais est exportée
au début de la tâche. Une édition dans le conteneur peut donc faire échouer la
comparaison avec cette copie. Le fold ne reconstruit rien depuis le fichier final.

Le plugin natif ne fournit aucune racine de conteneur. Il partage la limite
de diagnostics, portée à 128 pour couvrir les 80 tours usuels avec une marge.
Les 12 places de preuves, les verrous et le format restent inchangés. Au-delà
des limites, une absence reste possible. Conserver un motif ne crée aucune preuve.

## Vérifications

814 tests réussis dans les suites Code Memory, diagnostics #174 et Vibe SWE-Bench.
Les deux régressions de `experiments/tests/test_capture_diagnostics_174.py`
échouaient respectivement avec zéro assemblage et un motif manquant. Les
fenêtres de même version restent exploitables après modification du fichier.
Le test #196 de bout en bout part d'un stock vide, admet une carte sur le
symbole `beta` avec un proposeur simulé et la livre au grep de la tâche suivante.
Une sortie tronquée, une déclaration incomplète et un texte modifié restent refusés.

## Essai réel autorisé, hors qualification

Sur `django__django-11066`, Vibe et `deepseek-v4-1-flash-1017` ont résolu la
tâche en 22 tours avec le profil dérivé. Trois captures, quatre observations
entières issues des tests de gestion des types de contenu, quatre unités
conservées, zéro absence. Le fold compte aussi six `unattested-path`, huit
`text-not-in-file` et trois `uncovered-line`. Estimation API de 0,016539492 USD.

Le proposeur réel a été appelé séparément après cette seule tâche, sur le
digest sauvegardé, avec sortie dans un autre répertoire. Il a admis trois
cartes à preuve symbolique pour 0,005799556 USD estimés. La cadence normale
de cinq tâches n'a pas été modifiée.

Une seconde conversation Vibe sur la même révision a chargé ce stock figé.
La consigne de diagnostic demandait d'améliorer l'aide de `removestalecontenttypes`
après examen des tests de gestion, sans indiquer leur chemin, les symboles
ni le contenu des cartes. Le grep de `remove_stale_contenttypes` dans
`tests/contenttypes_tests/test_management.py` a déclenché la livraison.
Les trois textes admis figurent dans le journal natif du hook `post_tool`.
Le relais compte 17 appels, trois cartes, 1 132 caractères et 283 tokens
estimés. Coût estimé du suivi de 0,008132492 USD.

Le suivi est une tâche construite pour favoriser le recouvrement, hors du
manifeste. Après la livraison, Vibe a consulté des sources externes via
ses outils, puis a atteint les 12 tours sans produire de patch. Aucune
conclusion sur la résolution de ce suivi, l'utilité des cartes, la fréquence
naturelle de réutilisation ou les économies de tokens. Le total estimé pour
les trois étapes payantes est de 0,030471540 USD au tarif du dépôt.

## Série Django de développement, dix tâches appariées

Les lignes finales de `run-203/results` donnent 10/10 résolutions par bras.
La baseline inclut des patchs réévalués après incident du grader. Ne pas
additionner les sauvegardes de tentatives aux résultats finaux. La somme de
`tokens_total` passe de 4 127 897 à 4 785 179 (+15,9 %). Les lignes du bras
mémoire indiquent séparément environ 43 511 `optimizer_tokens`. Le delta brut
ne mesure ni le coût isolé des cartes ni l'effet causal du proposeur.

Pour reproduire hors ligne, trier les dix répertoires de tentatives
`code-memory-only--development/django_s0` par position, à partir de 1.
Pour chaque fiche du JSON de `code_memory_state`, prendre les seules positions
strictement postérieures à `life.promoted_at`. Chercher sans distinction de
casse dans les arguments des blocs `tool_use` de `transcript.jsonl` le chemin
relatif complet, le dernier composant du symbole et le nom de fichier de
`spec.proof`. Exclure les réponses, qui peuvent déjà contenir les cartes.

| Preuve | Admission après la tâche | Tâches suivantes | Chemin complet ou nom de méthode | Nom de fichier seul |
|---|---:|---:|---:|---:|
| DatabaseClient.runshell | 4 | 6 | 0 | 0 |
| Model._save_parents | 9 | 1 | 0 | 1 |
| Model._save_table | 9 | 1 | 0 | 1 |

Sur huit couples fiche–tâche possibles avant contrôle de validité, aucune
mention directe manquée n'est visible. Dans `django__django-11119`, l'appel
`chatcmpl-tool-b50dfea9e719fcda` lit `django/template/backends/base.py`.
Son résultat dans `vibe-trace.jsonl` contient les deux textes d'injection
des fiches de `django/db/models/base.py` (909 caractères comptés sur la tâche).
Le signal faible de `match_strength` accepte le nom commun `base.py`.
La tâche porte sur l'autoéchappement des templates. Les deux livraisons
semblent hors sujet.

Cette mesure ignore les alias, les symboles vus seulement dans les résultats
et les connaissances qui auraient pu être admises plus tôt. Elle ne permet
pas d'estimer le recouvrement global des tâches. La spec autonome qui évalue
ces trois populations est #209 ; le déclenchement par homonymie de nom de
fichier, distinct de cette mesure, y fait l'objet d'un ticket dédié.
