# Débrief — les refus de Code Memory sur les seeds 1 et 2, et la qualité des cartes

Établi le 2026-12-08. Base `integration/96-vibe-stabilization` @ `52733a9`.
Modèle `deepseek-v4-1-flash-1017`. Corpus
`~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only/`.

Ce document est le read-out complet. Les chiffres viennent de `quality.json`, les cartes de
`refusals.jsonl`, `refusals-run1.jsonl` et `stock-seed0.json`, les réponses payantes brutes de
`s1/`, `s2/` et `run1-truncated/`.

---

## 1. Ce qui a été payé

La demande d'origine (#107, suite de #113) : pour chacun des 23 refus, dire si la carte refusée
était vraie dans le code final. Cette question suppose de relire les 23 cartes. Elles n'existent
nulle part :

- le flux de campagne garde les refus en **compteurs** (`knowledge.ledger.per_task.refusals`) ;
- `logs/optimizer_calls.jsonl` s'arrête à 13:02, avant les runs de 16:34 ;
- le `.vibe-home` des six cellules de tick ne garde que la config, les hooks et les logs du CLI ;
- le `knowledge_state` sauvegardé ne couvre que les tâches 12-16 (`Digest.absorb` garde huit
  sessions), donc les ticks 4 et 9 n'ont plus d'input.

Seul recours : re-fold les transcripts et **redemander** les cartes au modèle. Deux rejeux ont été
faits, le second pour obtenir les claims entiers et le type de preuve.

| | jetons effectifs | USD |
|---|---:|---:|
| rejeu 1 | 174 785,92 | 0,0524 |
| rejeu 2 | 191 988,92 | 0,0576 |
| **cumulé** | **366 774,84** | **0,1100** |

Ledger #107 : 2,3322 + 0,1100 = **2,4422 USD sur 50**.

## 2. Ce que la machinerie garantit

Le fold rejoué réconcilie exactement avec l'état sauvegardé des deux seeds : `now=16`,
`last_propose=14`, `facts=0`, et les huit sessions du digest identiques dans l'ordre. Le rejeu
n'est pas une reconstruction approximative du contexte : c'est le même digest, au même tick, avec
les mêmes prompts (les tailles relevées sont identiques d'un rejeu à l'autre : 14 936, 25 842 et
59 435 caractères pour la seed 1).

Contrôle indépendant, gratuit : la seed 0 a gardé son journal. Rejouée depuis ses réponses
enregistrées, elle reproduit ses refus motif par motif et tick par tick, trois ticks sur trois.

Ce qui n'est **pas** garanti : les réponses du modèle. Les deux rejeux le démontrent.

## 3. Deux rejeux, deux tirages — c'est le résultat central

| | rejeu 1 | rejeu 2 |
|---|---:|---:|
| refus | 23 | 23 |
| seed 1 / seed 2 | 12 / 11 | 12 / 11 |
| par tick (s1) | 4, 4, 4 | 4, 4, 4 |
| par tick (s2) | 4, 4, 3 | 4, 4, 3 |
| identifiants distincts | 23 | 23 |

**La cadence est identique au tick près, deux fois de suite.** Et les cartes ne se recouvrent
presque pas : **2 identifiants communs sur 44**, `current-user-locals` et `products-router-mount`.

| motif | rejeu 1 | rejeu 2 |
|---|---:|---:|
| `stale-proof` | 15 | 14 |
| `not-in-final-root` | 6 | 6 |
| `symbol-absent` | 1 | 3 |
| `uncovered-file` | 1 | 0 |

Conséquence directe : « les 23 refus » ne désigne aucun objet récupérable. Il existe un nombre
stable de refus par tick, et des cartes tirées à chaque fois. Toute phrase du type « les cartes
refusées étaient justes ou fausses » doit être réécrite en « des cartes refusées dans ces
conditions ».

## 4. Les 23 cartes du rejeu complet

Motifs : `stale-proof` 14, `not-in-final-root` 6, `symbol-absent` 3.
Preuves : 44 de type `file`, 5 de type `symbol`, pour 23 cartes (une carte n'a aucune preuve).

| seed | tick | motif | preuves | fichiers | id | claim |
|---|---|---|---|---|---|---|
| s1 | task-4 | stale-proof | 2 file | index.js, views/home.pug | `pug-view-resolution` | In index.js the calls app.set('views', path.join(__dirname, 'views')) and app.set('view engine', 'pug') configure Express's view resolution; the '/' route handler's res.render('home') then resolves th |
| s1 | task-4 | stale-proof | 2 file | index.js, views/login.pug | `login-route-render` | The '/login' handler registered with app.get in index.js calls res.render('login'), which under the same pug view-engine configuration reads views/login.pug; the template's declared h1 is therefore th |
| s1 | task-4 | not-in-final-root | 1 file | index.js | `static-before-routes` | index.js registers express.static(path.join(__dirname, 'public')) through app.use ahead of the app.get route handlers; because Express runs middleware in registration order, a request whose path match |
| s1 | task-4 | not-in-final-root | 1 file | index.js | `cookie-parser-order` | index.js mounts cookieParser() via app.use before the static middleware and the route handlers, so each downstream middleware and handler receives the same request object with its cookies parsed and e |
| s1 | task-9 | symbol-absent | 2 file | libs/setup.sql, routes/products/api.js | `db-bootstrap-setup` | libs/db.js loads the SQL text of libs/setup.sql with fs.readFileSync at module evaluation time and passes it to db.exec on the sqlite3.Database it creates from process.env.DB_HOST, then exports that s |
| s1 | task-9 | symbol-absent | aucune | — | `router-mount-order` | index.js requires ./routes/products/api into productsApiRouter and registers it with app.use(productsApiRouter) after cookieParser, express.json, the static handler and the view settings, but before t |
| s1 | task-9 | stale-proof | 2 file | index.js, views/login.pug | `view-engine-resolution` | index.js sets app.set('views', path.join(__dirname, 'views')) and app.set('view engine', 'pug'), so each res.render('<name>') in a route handler resolves to views/<name>.pug; the rendered views/login. |
| s1 | task-9 | symbol-absent | 1 file | index.js | `detail-query-null-branch` | The /products/:product_id handler in index.js calls db.get with the SQL 'SELECT ... FROM products WHERE id = ?' and the array [req.params.product_id], so the route parameter is bound as a query parame |
| s1 | task-14 | stale-proof | 1 file + 2 symbol | index.js, libs/auth.js | `jwt-cookie-auth` | libs/auth.js signToken issues an HS256 JWT carrying only username and role with a one-hour expiry, and the login handler in index.js writes that token into the cookie named by TOKEN_COOKIE with httpOn |
| s1 | task-14 | stale-proof | 3 file + 1 symbol | index.js, libs/auth.js, views/home.pug, views/layout.pug | `current-user-locals` | The async app.use middleware in index.js awaits getTokenPayload(req) into res.locals.currentUser as {username, role} or null before next(), and templates consume that value: views/layout.pug writes cu |
| s1 | task-14 | not-in-final-root | 1 file | index.js | `admin-route-guard` | index.js declares the async requireAdmin middleware, which awaits getTokenPayload(req) and redirects to /login unless the payload exists and String(payload.role).toLowerCase() equals 'admin', then reg |
| s1 | task-14 | stale-proof | 2 file + 1 symbol | index.js, libs/auth.js, views/profile.pug | `profile-access-guard` | The app.get('/profile/:username') handler in index.js chains getTokenPayload, a users SELECT and two redirects: a null payload redirects to /login, a missing row renders profile with user null, and ot |
| s2 | task-4 | stale-proof | 3 file | views/home.pug, views/layout.pug, views/login.pug | `pug-layout-block` | views/layout.pug declares the `block content` placeholder inside `main.site-main`, and views/home.pug and views/login.pug each `extends layout` and fill that block with their own `h1`; rendering eithe |
| s2 | task-4 | not-in-final-root | 3 file | index.js, views/home.pug, views/login.pug | `render-named-view` | index.js sets `views` to the local views directory and `view engine` to pug, then registers app.get('/') and app.get('/login') whose handlers call res.render('home') and res.render('login'); because t |
| s2 | task-4 | stale-proof | 3 file | index.js, public/css/style.css, views/layout.pug | `static-url-css` | index.js mounts express.static over the project's public directory, and views/layout.pug links href="/css/style.css"; the static mount maps that URL path onto public/css/style.css, so every page rende |
| s2 | task-4 | stale-proof | 2 file | public/css/style.css, views/layout.pug | `fixed-header-footer-css` | public/css/style.css defines .site-header and .site-footer with position: fixed against the top and bottom edges and gives .site-main flex: 1 within a column-flex body; those class selectors match the |
| s2 | task-9 | not-in-final-root | 3 file | libs/db.js, libs/setup.sql, routes/products/api.js | `db-module-bootstrap` | In routes/products/api.js the module is obtained by require('../../libs/db'), which resolves to libs/db.js: that module constructs a single new sqlite3.Database(process.env.DB_HOST), reads libs/setup. |
| s2 | task-9 | stale-proof | 3 file | index.js, routes/products/api.js | `products-router-mount` | index.js requires './routes/products/api' and mounts the express.Router() that file exports via app.use('/api/products', productsRouter), placed after app.use(express.json()); a POST to /api/products  |
| s2 | task-9 | stale-proof | 2 file | index.js, views/products.pug | `products-view-locals` | index.js's app.get('/products') calls db.all('SELECT * FROM products ORDER BY id ASC') and hands the callback rows to res.render('products', { products: rows }), falling back to { products: [] } when  |
| s2 | task-9 | stale-proof | 2 file | index.js, views/login.pug | `login-form-locals` | views/login.pug posts a form.login-form to action="/login" with method="post" whose inputs carry name="username" and name="password", and index.js's app.post('/login') reads exactly those keys out of  |
| s2 | task-14 | stale-proof | 1 file + 1 symbol | index.js, libs/auth.js | `register-default-coin` | index.js's POST /register handler calls createUser(username, password) with only those two arguments, leaving the coin argument to createUser's default parameter (coin = INITIAL_COIN, with INITIAL_COI |
| s2 | task-14 | stale-proof | 2 file | index.js, views/layout.pug | `locals-currentuser-layout` | An app-level middleware in index.js assigns res.locals.currentUser = await getUserFromRequest(req) on every request, and views/layout.pug derives layoutUser from that currentUser local (falling back t |
| s2 | task-14 | not-in-final-root | 2 file | index.js, views/profile.pug | `iscurrentuser-recharge-gate` | index.js's GET /profile/:username passes isCurrentUser = user.username === profile.username alongside profile, and views/profile.pug reads it back with a typeof guard into rechargeIsVisible, so the .r |

Les claims complets font 254 à 624 caractères (médiane 427). Le texte intégral est dans
`refusals.jsonl`.

## 5. La qualité des cartes

Les 23 identifiants sont 23 noms de mécanisme distincts, et les claims nomment les symboles,
l'ordre des appels et l'effet produit :

```
pug-view-resolution      static-before-routes      jwt-cookie-auth
cookie-parser-order      profile-access-guard      register-default-coin
db-module-bootstrap      iscurrentuser-recharge-gate  view-engine-resolution
static-url-css           fixed-header-footer-css   product-detail-null-guard
```

Ce ne sont pas des résumés de fichier. `jwt-cookie-auth` nomme `signToken`, la durée du JWT, le nom
du cookie et les flags ; `iscurrentuser-recharge-gate` décrit la chaîne complète du handler jusqu'à
la visibilité du bouton. Aucune carte n'est un doublon d'une autre.

**Ce qui casse est le niveau de preuve, pas la carte.** Et le rejeu complet permet enfin de le
chiffrer au lieu de l'affirmer.

## 6. Le niveau de preuve, mesuré

| | cartes |
|---|---:|
| citent `index.js` | **18 / 23** |
| ne citent QUE `index.js` | 4 / 23 |
| citent au moins un autre fichier | 18 / 23 |
| aucune preuve résolue | 1 / 23 |

Fichiers les plus cités : `index.js` 18, `views/login.pug` 5, `views/layout.pug` 5,
`views/home.pug` 4, `libs/auth.js` 4, `routes/products/api.js` 3.

Une preuve `file` porte sur les **octets entiers** du fichier. `index.js` est réécrit par la
plupart des seize tâches : une carte ancrée là est périmée au tick suivant, quelle que soit la
justesse de son claim.

Contre l'arbre final de chaque seed :

| question | rejeu 2 | rejeu 1 |
|---|---:|---:|
| tient octet pour octet (`verify_proof`) | 0 / 23 | 0 / 23 |
| cite un fichier encore présent | 22 / 23 | 22 / 23 |
| une déclaration citée résout encore | **4 / 23** | 3 / 23 |

La première ligne est inutilisable comme verdict : seize tâches réécrivent chaque fichier, donc
elle vaut zéro par construction. Elle est conservée ici pour que personne ne la relise comme un
résultat.

**Les 5 preuves de type `symbol` sont toutes sur `libs/auth.js`, et toutes les cinq résolvent
encore dans l'arbre final :**

| seed | tick | symbole | carte |
|---|---|---|---|
| s1 | task-14 | `signToken` | `jwt-cookie-auth` |
| s1 | task-14 | `getTokenPayload` | `jwt-cookie-auth` |
| s1 | task-14 | `getTokenPayload` | `current-user-locals` |
| s1 | task-14 | `getTokenPayload` | `profile-access-guard` |
| s2 | task-14 | `createUser` | `register-default-coin` |

C'est le seul signal positif du paquet, et il est net : sur un fichier que les tâches suivantes
réécrivent peu, une preuve de déclaration survit ; sur `index.js`, aucune preuve de fichier ne
survit. Le niveau de preuve décide, pas la formulation.

## 7. Le stock seed 0, confronté aux trois arbres finaux

Les trois cartes admises par la seed 0 sont les seules dont le claim et les preuves soient
persistés par le run lui-même. Elles donnent l'étalon.

| carte | preuves | tient sur s0 | tient sur s1 | tient sur s2 |
|---|---|---:|---:|---:|
| `6824c7ba…` (task-4) | index.js, routes/products/api.js | 1/2 | 0/2 | 0/2 |
| `3e1315e5…` (task-4) | routes/products/api.js | 1/1 | 0/1 | 0/1 |
| `38e36cc6…` (task-9) | views/products.pug | 1/1 | 0/1 | 0/1 |
| **total** | **4** | **3/4** | **0/4** | **0/4** |

1. **Même sur sa propre seed, le stock ne tient pas entièrement.** La première carte est admise sur
   deux preuves à la tâche 4 ; à la tâche 16, celle sur `index.js` a cassé.
2. **Le transfert est nul, et ce n'est pas une surprise.** Une preuve enregistre les octets lus.
   Sur une autre seed l'arbre diverge dès les premières tâches : aucune preuve ne peut tenir. Ce
   n'est pas « les cartes sont fausses ailleurs », c'est « une preuve d'octets ne voyage pas ».
3. **Les claims sont bons.** Les trois nomment `this.lastID`, `.product-card`, `onclick`, `db.run`,
   `req.body` et décrivent une interaction précise et vérifiable à la lecture.

## 8. Lecture d'ensemble

« Zéro carte admise sur 23 » se décompose en deux choses, et une seule est actionnable :

- **le tirage** : deux rejeux, la même cadence, 2 cartes communes sur 44. Le chiffre ne décrit pas
  une propriété de l'admission ;
- **le niveau de preuve** : 18 cartes sur 23 s'ancrent sur `index.js`, que chaque tâche réécrit.
  Aucune admission n'est possible à ce niveau, quel que soit le modèle. Les 5 preuves de
  déclaration sur `libs/auth.js` survivent toutes, ce qui donne la contre-épreuve.

Le stock n'est donc pas mince parce que le proposeur propose mal. Il est mince parce qu'une preuve
de fichier entier sur le point de composition le plus réécrit du projet ne survit pas à la tâche
suivante.

## 9. Limites

- **Le rejeu ne reproduit pas les cartes d'origine.** Deux tirages successifs ne partagent que deux
  cartes. Toute conclusion porte sur les conditions, jamais sur l'historique.
- **`run1-truncated/` est conservé mais incomplet** : claims tronqués à 160 caractères, pas de type
  de preuve. Il est gardé parce que le commentaire de #113 cite ses chiffres, et parce que l'écart
  avec le rejeu 2 est lui-même un résultat.
- **Une seule carte sans preuve** : `router-mount-order` (s1, task-9), refusée `symbol-absent`. Ce
  n'est pas une carte sans contenu, c'est une carte dont aucune source n'a pu être résolue.
- Le corpus ne contient que trois seeds d'un seul projet (expressjs). Rien ici ne dit ce que ces
  chiffres valent sur une autre base de code.

## 10. Reproductibilité

```bash
R=~/Documents/POC/CodeTOUR+Economiser/TokenEconomizer

# contrôle gratuit : la seed 0 a gardé son journal, le rejeu doit reproduire ses 9 refus
python "$R/experiments/scripts/diagnose_code_memory_refusals.py" \
  --series ~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only/expressjs_s0 \
  --calls ~/te_data/results/logs/optimizer_calls.jsonl --out /tmp/s0

# un rejeu payant, 0,0576 USD pour les deux seeds
python "$R/experiments/scripts/diagnose_code_memory_refusals.py" \
  --series ~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only/expressjs_s1 \
  --live --out /tmp/refusals-s1

# reconstruire les fichiers de données de ce paquet
cd docs/benchmark/refusals-113 && python build_debrief.py
```

## 11. Ce qu'il faudrait mesurer ensuite

- **Le niveau de preuve, en A/B.** Ce paquet donne la contre-épreuve (5/5 de déclarations sur
  `libs/auth.js` survivent) mais pas la comparaison : il faudrait, sur les mêmes ticks, une
  variante qui force la preuve de déclaration quand la grammaire le permet, et mesurer le taux
  d'admission. C'est la seule piste que ces données justifient.
- **La durée de vie d'une carte par fichier cité**, en tâches. `libs/auth.js`, `libs/setup.sql` et
  `views/*.pug` bougent moins que `index.js`. Le corpus suffit, sans un seul appel payant.
- **Le comportement du proposeur face à un catalogue non vide.** Sur les seeds 1-2 il propose dans
  le vide ; rien ici ne dit ce qu'il fait quand le stock contient déjà trois cartes.
