# AI COMMANDER — API HTTP et page mobile (v0.14)

## Ce que c'est

Une **seconde surface**, a cote du serveur de test local (`app.py`, laisse
intact). Elle expose le coeur reel — projets, taches, missions, evaluations,
couts — en JSON, et sert une page web installable sur l'ecran d'accueil d'un
telephone Android.

- Toutes les routes `/api/v1/*` exigent un jeton `Authorization: Bearer`.
- L'API ecoute en boucle locale (127.0.0.1). Le TLS est termine par un proxy
  public devant elle.
- Ce n'est pas une reecriture du coeur : l'API appelle `Commander`,
  `MissionEngine` et `VerificationEngine`, et ne decide rien a leur place.

## Lancer

```bash
cd Agent-Commander

# 1. creer un jeton (il n'est affiche qu'une seule fois)
PYTHONPATH=src python3 -m ai_commander.interfaces.server.api token-create --name telephone

# 2. demarrer l'API
PYTHONPATH=src python3 -m ai_commander.interfaces.server.api serve --port 8770
```

Options : `--db` (defaut `AI_COMMANDER_DB`), `--workspace` (bac a sable des
commandes), `--host` (127.0.0.1 par defaut), `AI_COMMANDER_API_PORT`.

Gestion des jetons :

```bash
... api token-list
... api token-revoke --id 3
```

## Exposition par proxy public (Caddy)

L'API parle HTTP en clair, uniquement sur la boucle locale. Le proxy est le
seul point d'entree public, et **rien d'autre ne doit etre derriere lui** :

```
commander.example.com {
    encode zstd gzip
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "no-referrer"
    }
    reverse_proxy 127.0.0.1:8770
}
```

- Seuls 80 et 443 sont ouverts sur la machine ; 8770 reste ferme au pare-feu.
- Le jeton reste obligatoire meme derriere le proxy : le TLS protege le
  transport, pas l'acces.
- Caddy obtient et renouvelle le certificat tout seul (nom de domaine requis).

## Jeton

- Deux scopes : `read` (lecture) et `run` (actions). `run` couvre `read`.
- La base ne garde que l'empreinte SHA-256 et un prefixe court (`ac_StlRomL…`).
  Le jeton en clair n'est affiche qu'a la creation : il ne peut pas etre
  retrouve ensuite.
- Il n'est jamais accepte dans l'URL ni ecrit dans le journal.
- La page mobile le garde dans le stockage local du navigateur. En cas de
  perte du telephone : `token-revoke`.

**La coquille est publique.** Les fichiers de la page (`/`, `/app.js`,
`/app.css`, `/manifest.webmanifest`, `/sw.js`, les icones) se chargent sans
jeton, parce qu'un navigateur ne peut pas envoyer d'en-tete quand il ouvre une
page. Ils ne contiennent aucune donnee : tout ce qui est prive passe par
`/api/v1/*`, jeton obligatoire. C'est la seule exception, et elle est testee.

## Routes

Lecture (scope `read`) :

| Methode | Adresse | Role |
|---|---|---|
| GET | `/api/v1/health` | etat, version, arret d'urgence, jobs actifs |
| GET | `/api/v1/inbox` | file de validation : livrable + ce qui lui manque |
| GET | `/api/v1/projects` | projets, compteurs, budget, depense, mode |
| GET | `/api/v1/projects/{id}` | etat complet : taches, missions, autorisations, plan |
| GET | `/api/v1/projects/{id}/tasks` | taches avec mission, livrable, evaluation |
| GET | `/api/v1/projects/{id}/tasks/{tid}` | une tache et toutes ses evaluations |
| GET | `/api/v1/projects/{id}/missions` | missions |
| GET | `/api/v1/projects/{id}/cost` | budget, depense, cout par producteur |
| GET | `/api/v1/projects/{id}/log?limite=100` | journal |
| GET | `/api/v1/projects/{id}/bilan` | bilan honnete (JSON + texte) |
| GET | `/api/v1/projects/{id}/plan` | plan en attente, en lecture seule |
| GET | `/api/v1/projects/{id}/authorizations` | autorisations (lecture seule) |
| GET | `/api/v1/projects/{id}/grants` | autorisations permanentes |
| GET | `/api/v1/producers` | producteurs declares |
| GET | `/api/v1/models?projet_id=&tache_id=` | catalogue de modeles, prix connus, `gratuit`, `prix_connu`, modeles enregistres, modele effectif |
| GET | `/api/v1/missions/{id}` | mission, brief, livrables, evaluations |
| GET | `/api/v1/jobs`, `/api/v1/jobs/{id}` | travaux et leur etat |

Ecriture (scope `run`) :

| Methode | Adresse | Role |
|---|---|---|
| POST | `/api/v1/projects` | creer un projet |
| POST | `/api/v1/projects/{id}/objectives` | ajouter un objectif |
| POST | `/api/v1/projects/{id}/constraints` | ajouter une contrainte |
| POST | `/api/v1/projects/{id}/tasks` | ajouter une tache |
| POST | `/api/v1/tasks/{tid}/status` | statut parmi `a_preparer`, `prete`, `bloquee`, `annulee` |
| POST | `/api/v1/tasks/{tid}/validate` | validation par l'utilisateur (avec preuve, voir plus bas) |
| POST | `/api/v1/missions` | creer une mission pour une tache prete |
| POST | `/api/v1/missions/{id}/run` | envoyer la mission (job, `Idempotency-Key`) |
| POST | `/api/v1/missions/{id}/evaluate` | controler le dernier livrable (job) |
| POST | `/api/v1/missions/{id}/correct` | preparer une correction apres echec |
| POST | `/api/v1/stop` | arret d'urgence |
| POST | `/api/v1/grants/{id}/revoke` | revoquer une autorisation permanente |
| POST | `/api/v1/projects/{id}/model` | choisir le modele d'un projet (`{"modele": "<id>"}`, `null` pour retirer) |
| POST | `/api/v1/tasks/{tid}/model` | choisir le modele d'une tache (il l'emporte sur le projet) |

Erreurs toujours en JSON `{"erreur": "...", "code": "..."}`, jamais de stack
trace. 401 sans jeton, 403 sans scope, 404 inconnu, 409 etat refuse, 413 corps
trop gros (1 Mio).

## Ce que l'API ne peut pas faire

Ces verbes n'existent pas ici, volontairement. L'API peut restreindre et
arreter ; elle ne peut jamais desserrer :

- decider une autorisation (`commander auth-decide`) ;
- changer de mode (`mode-set`) ;
- creer une autorisation permanente (`grant`) ;
- changer le budget (`budget-set`) ;
- accepter ou refuser un plan (`plan-accept`, `plan-reject`) ;
- lever l'arret d'urgence (`resume`) ;
- lancer l'autopilot ;
- ecrire dans la memoire ;
- declarer un producteur ;
- valider une tache en echec (`validate --force`) ;
- poser les statuts `a_verifier`, `resultat_recu`, `a_corriger` ou `validee`
  (ils viennent du moteur ou de la validation, jamais d'un client).

Le test `test_verbes_qui_desserreraient_nexistent_pas` verrouille cette liste.

## Validation depuis le telephone

La file est calculee a partir de la base : ce sont les taches au statut
`a_verifier`. C'est **la meme file** que celle que voit le serveur
(`commander bilan`, `commander validate`) : il n'y a pas deux files.

L'ecran montre le livrable complet, les controles (reussis, en echec, non
verifiables), les criteres laisses au jugement humain et la coherence entre
l'annonce du producteur et les controles. Le bouton reste desactive tant que
la case « j'ai lu le livrable et ses manques » n'est pas cochee.

Cote serveur, `POST /tasks/{id}/validate` exige :

```json
{"confirme": true, "livrable_id": 12, "evaluation_id": 7}
```

Si un nouveau livrable ou une nouvelle evaluation est arrive entre l'affichage
et le clic, le serveur repond 409 et la tache reste en attente : on ne valide
jamais ce qu'on n'a pas vu. Aucun `--force` n'est expose.

## Jobs

`run_mission` peut bloquer jusqu'a 600 s chez un producteur : une requete HTTP
ne peut pas attendre cela, et un reseau mobile qui rejoue ne doit pas lancer
deux missions facturees. Donc :

- `POST .../run` et `.../evaluate` rendent `202` avec un job persiste ;
- `Idempotency-Key` (en-tete ou champ `cle_idempotence`) : la meme cle rend le
  meme job, sans second envoi ;
- un seul worker execute les jobs l'un apres l'autre ;
- au demarrage, les jobs restes en attente ou en cours passent en echec
  (« interrompu par un redemarrage ») : le serveur ne rejoue pas tout seul un
  travail qui coute de l'argent ;
- la page interroge `GET /jobs/{id}` toutes les 2 s pendant le travail.

## Deux pieges du code, traites

1. `sqlite3.connect` sans `check_same_thread` derriere un `ThreadingHTTPServer` :
   chaque requete et chaque job ouvrent **leur propre connexion**, refermee
   aussitot. Aucun objet de base ne traverse un fil.
2. `run_mission` peut bloquer 600 s : il tourne dans un job, pas dans la
   requete (voir plus haut).

Un troisieme, plus discret : en HTTP/1.1, un corps de requete non lu
desynchronise la connexion suivante. Le corps est donc lu avant
l'authentification, et une requete trop grosse (413) ferme la connexion.

## La page mobile

`src/ai_commander/interfaces/server/static/` : HTML, CSS, JavaScript sans
dependance, manifeste et deux icones. Cinq vues : file d'attente, projets,
projet (taches, missions, autorisations, couts, journal, plan), modeles, reglages.
L'ecran « Modeles » montre le modele effectif avec son prix, la liste avec le prix
de chaque ligne (« cout inconnu » quand il n'y en a pas), et le choix pour un projet
ou une tache. Choisir un modele est de la configuration : l'API l'accepte, le
journalise, et renvoie le prix ; rien n'y desserre une autorisation.

- Installation : Chrome Android, menu puis « Ajouter a l'ecran d'accueil ».
  La page s'ouvre en plein ecran.
- Hors ligne : la coquille est mise en cache par le service worker. L'API n'est
  **jamais** mise en cache : elle donne l'etat reel, un cache y mentirait.
- Aucune donnee n'est inseree en HTML : tout passe par `textContent`, y compris
  le contenu des livrables, qui vient d'un modele et reste non fiable.

## Limites honnetes

- Un seul utilisateur. Pas de comptes multiples, pas de limitation de debit
  (jeton de 32 octets, usage personnel) : a ajouter avant tout partage.
- Pas de WebSocket ni de notification push : la page interroge l'API.
- La coquille est publique (voir plus haut).
- SQLite : ecritures serialisees, pas de replication. Suffisant pour un VPS
  personnel, pas pour plusieurs utilisateurs simultanes.
- Pas d'envoi de livrable depuis le telephone : on lit, on decide, on lance.
  Le contenu se produit sur le serveur.
- Le plan est en lecture seule depuis le telephone : l'accepter engage le
  projet, cela reste sur le serveur.
- `gratuit` et `prix_connu` sont deux champs distincts : un modele publie a 0 est gratuit avec un
  cout connu de 0, un modele sans prix a `prix_connu: false` et passe par l'approbation.
- Le choix du modele est ouvert depuis le telephone, mais on ne peut pas y
  enregistrer un modele a la main ni recuperer les prix : cela reste sur le
  serveur (`modele-ajouter`, `modele-retirer`, `modeles-rafraichir`).

## Tests

```bash
PYTHONPATH=src python3 -m unittest tests.unit.test_api -v
```

22 tests : jeton obligatoire sur chaque route, scopes, jetons revoques,
coquille publique, verbes interdits absents, file de validation (livrable et
manques), refus si le livrable a change, validation reelle de bout en bout,
envoi en job avec idempotence, evaluation en job, arret d'urgence sans reprise,
job interrompu marque en echec.
