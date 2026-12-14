# Audit local des tentatives attestées (#217)

La collecte est désactivée par défaut. Pour un rejeu hors ligne ou une série déjà autorisée,
préparer un répertoire privé hors de tout dépôt Git et hors des résultats publiables.
Indiquer le manifeste en lecture seule tel qu'il existe au démarrage du benchmark.

```sh
export TE_CODE_MEMORY_ARTIFACTS="$HOME/.local/state/te-audit"
export TE_CODE_MEMORY_MANIFEST="$HOME/bench/manifest.json"
```

Dans Docker, monter ces deux chemins séparément et utiliser leurs chemins absolus dans le
conteneur. Le répertoire des artefacts doit être accessible en écriture. Le benchmark refuse
un chemin relatif ou interne à son propre dépôt. Aucune variable ne lance de campagne.

Chaque instance crée un dossier privé `series-*` (mode 0700). Le numéro de tâche suit l'ordre
du benchmark. Les documents portent l'identité de série, les résultats, le chemin et le SHA-256
du manifeste initial, et le HEAD du benchmark quand Git y a accès. Un manifeste non fourni
ou un HEAD inaccessible donne `null`. Conserver le manifeste original à part. Un HEAD ne
garantit pas la propreté du checkout.

* `00001/001/attempt.json` nomme la tentative, sa racine attestée, son HEAD éventuel et le
  montage. Croiser `calls` dans l'ordre des retours du hook avec les `tool_use_id` des
  captures et refus de `index.json`. Cette copie avant purge garde les empreintes à la lecture.
  Contrôler son SHA-256 avec `index_sha256`. Une valeur nulle signale un index absent,
  même si le magasin était armé (`armed`).
* `00001/cycle.json` garde les unités ordonnées de chaque tentative, leurs refs, symboles
  et coûts. Les unités avec `excluded: null` forment le préfixe retenu. `budget-cap` marque
  le premier dépassement, `after-cap` les observations suivantes. `window_exits` nomme
  les sessions sorties de la fenêtre, y compris entre deux tentatives. Une session absente
  donne `units: null`, une session sans observation mesurée donne `[]` et coûte zéro.
* `presented` est la section exacte construite pour le proposeur, y compris en mode partagé.
  Elle reste nulle sans cette construction. Elle ne prouve pas qu'un service distant a répondu.
  `candidates` vaut `null` sans lot soumis à l'admission et `[]` pour un lot vide. Les
  candidats filtrés avant admission, dont ceux au-delà du quota, sont hors mesure.
  Pour chaque décision, suivre les refs vers le catalogue puis `card` vers `delivered[].id`
  des tâches suivantes. La catégorie est une convention de chemin (répertoires de tests,
  noms usuels de fichiers de tests, sinon production). Sans chemin ou symbole, elle reste
  inconnue. Les tâches ignorées avant le fold peuvent ne laisser aucun artefact.

Prévoir deux petits fichiers de métadonnées par tâche à tentative unique, plus l'index s'il
existe. Chaque appel ajoute au cycle le digest rendu en JSON, potentiellement répétitif.
Huit sessions à 16 000 caractères représentent jusqu'à 128 000 caractères d'observations
facturées avant rendu. Les commentaires, métadonnées et échappements JSON empêchent
d'en déduire une borne en octets. Mesurer avec `du -sh "$TE_CODE_MEMORY_ARTIFACTS"/series-*`.

Le digest contient du code et du contexte utilisateur. Garder tous ces fichiers privés,
sans publication ni ajout à Git. Aucune transcription brute n'est copiée. Après vérification,
supprimer le seul dossier `series-*` identifié pour cette série, puis désactiver la collecte
avec `unset TE_CODE_MEMORY_ARTIFACTS TE_CODE_MEMORY_MANIFEST`. La purge automatique
des captures du produit ne supprime pas cette copie.
