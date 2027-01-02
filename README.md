# AI COMMANDER - v0.14

Agent de gestion de projets et de production IA. Python 3.12 + bibliotheque standard (SQLite, urllib), avec une seule dependance externe : pypdf (lecture PDF). L'execution de code demande Linux avec bubblewrap.

## Installation (Linux)

    cd Agent-Commander
    uv sync                      # ou : python3 -m venv .venv && . .venv/bin/activate
    cp .env.example .env         # puis remplis les cles necessaires (Anthropic ou Gemini)
    sudo apt install bubblewrap  # execution de code isolee ; sans lui, elle est refusee

L'execution de code (critere `executer_ok`, commande `commander executer`) passe
par un bac a sable bubblewrap. Sans `bwrap` installe et capable de demarrer,
l'execution est **refusee** : aucune commande ne part sans isolation. C'est
volontaire, et c'est ce que verifient les tests de `tests/safety/`.

## Verifier

    uv run python -m unittest discover -s tests -t . -v      # 352 tests
    # tests seulement : pillow (images des tests) et poppler-utils (pdftotext) ;
    # la CI les installe, voir .github/workflows/python-tests.yml
    uv run commander demo                                    # chaine complete sans cle API

## Arborescence du projet

Le depot, a la racine :

    Agent-Commander/
    |-- README.md                            ce fichier
    |-- pyproject.toml                       paquet, dependance pypdf, commande « commander »
    |-- uv.lock                              versions figees pour uv
    |-- .env.example                         modele de configuration (cles, modele, prix, chemins)
    |-- .githooks/                           hook commit-msg : avertit si le co-auteur manque
    |-- .gitignore                           ce qui ne doit pas etre pousse (.env, base, dossier d'execution)
    |-- LICENSE                              licence du depot
    |-- NOTES-v0.4.txt ... NOTES-v0.14.txt   notes de version : ce qui a ete appris a chaque etape
    |-- docs/                                la documentation longue
    |   |-- ARCHITECTURE.md                  correspondance besoin -> code, regles, limites connues
    |   |-- ROADMAP.md                       ce qui reste a faire apres la v0.14
    |   |-- SERVEUR.md                       serveur de test local : lancement, API JSON, limites
    |   `-- API-HTTP.md                      API HTTP v0.14 : jeton, proxy public, page mobile
    |-- android/                             application Android v0.14 : file de validation, APK par GitHub Actions
    |-- scripts/                             setup-git.sh : configuration locale de la signature Git
    |-- data/                                donnees locales : base SQLite, dossier d'execution, travaux des producteurs
    |-- src/ai_commander/                    le code (detail ci-dessous)
    `-- tests/                               les tests (detail ci-dessous)

Le code :

    src/ai_commander/
    |-- i18n.py                        langue de l'interface (fr, en, ar) : messages, resolution
    |-- core/                          le CORE : regles, etats, autorisations
    |   |-- commander.py               facade : dependances, permissions, modes, budget, arret d'urgence, journal
    |   |-- models.py                  objets et etats (tache, mission, validation, autorisation, memoire)
    |   |-- criteria.py                lecture du langage de criteres d'acceptation
    |   |-- multifile.py               format des livrables a plusieurs fichiers
    |   `-- errors.py                  erreurs metier (permission, budget, arret, limite de tentatives...)
    |-- intelligence/                  ce qui propose et ce qui verifie
    |   |-- planner.py                 plan propose par un LLM : validation stricte, garde en attente
    |   |-- chat.py                    mode conversation : repond dans ta langue, propose, ne decide rien
    |   |-- evaluation.py              controle des livrables par criteres, jamais « certifie »
    |   |-- research.py                affirmations verifiees : chaque citation rechargee depuis sa source
    |   |-- reporting.py               bilan honnete : demande, envoye, retourne, controle, valide, reste
    |   |-- context_engine.py          contexte emotionnel isole : indices de ton seulement
    |   `-- resource_intelligence.py   comparaison des producteurs sur des faits observes
    |-- orchestration/                 le cycle d'une mission
    |   `-- mission_engine.py          brief, envoi autorise, collecte, corrections limitees, autopilot
    |-- producers/                     les producteurs et leurs adaptateurs
    |   |-- registry.py                catalogue en base, adaptateur construit a la demande
    |   |-- adapters.py                simulated, llm, kiro, muse
    |   `-- contracts.py               MissionRequest, MissionResult, interface d'adaptateur
    |-- execution/                     l'execution controlee
    |   |-- sandbox.py                 bubblewrap obligatoire, liste blanche, pas de shell, limites, delai
    |   `-- command_gateway.py         seule voie vers le bac a sable (arret + permission + journal)
    |-- memory/                        la memoire du projet
    |   |-- project_store.py           stockage SQLite : projets, taches, missions, livrables, journal, memoire
    |   `-- memory_service.py          6 categories, provenance, fiabilite, expiration, refus des secrets
    |-- knowledge/                     lire des documents
    |   |-- pdf_reader.py              lecture PDF : colonnes, tableaux, en-tetes, decoupage en morceaux
    |   |-- web_pages.py               texte VISIBLE d'une page web ; le texte masque est mis a part
    |   |-- images.py                  inventaire des images et schemas, OCR optionnel
    |   |-- fiche.py                   verification mecanique des citations, quarantaine des instructions lues
    |   `-- external_tools.py          un outil externe appris (pdftotext), avec verification croisee
    |-- production/                    missions de production visuelle
    |   |-- thumbnail.py               brief, choix du producteur, verification (dimensions, titre, logos)
    |   |-- clip.py                    brief clip 10 s, tentative unique, refus gere sans mensonge
    |   `-- runner.py                  enchaine choix, depot, attente et verdict pour la CLI
    |-- integrations/                  les services externes
    |   |-- llm.py                     clients Anthropic, Gemini et OpenRouter (urllib), LLM factice pour les tests
    |   |-- model_catalog.py           catalogue de modeles : liste statique, choix, prix reels caches
    |   |-- model-catalog.json         instantane du catalogue hermes-agent (MIT), repris tel quel
    |   |-- MODEL-CATALOG.md           provenance, date, licence et limites de cet instantane
    |   `-- web.py                     lecture web securisee : adresses internes refusees, redirections revalidees
    |-- config/                        la configuration
    |   `-- settings.py                lecture de .env et des variables d'environnement
    `-- interfaces/                    les points d'entree
        |-- cli/                       la ligne de commande
        |   |-- main.py                la commande « commander » et ses 67 sous-commandes
        |   `-- demo.py                chaine complete sans cle API (LLM factice, validations simulees)
        `-- server/                    le serveur de test local et l'API HTTP
            |-- app.py                 http.server sur 127.0.0.1 : documents PDF, questions, citations verifiees
            |-- api.py                 API HTTP v0.14 : routes JSON, jeton, jobs (docs/API-HTTP.md)
            |-- auth.py                jetons haches, scopes read / run
            |-- jobs.py                file de travaux, worker unique, cle d'idempotence
            |-- serializers.py         objets du coeur -> JSON
            |-- static/                page mobile installable (HTML, CSS, JS, manifeste, icones)
            |-- __main__.py            lancement par python -m ai_commander.interfaces.server
            `-- __init__.py            exports du serveur

Les tests :

    tests/
    |-- unit/                        le detail de chaque module (plan, evaluation, memoire, sandbox, serveur...)
    |-- integration/                 flux complets (apprentissage et memoire)
    |-- safety/                      garde-fous : arret, permissions, isolation du contexte emotionnel
    |-- fixtures/                    documents de test (guide ORBIS-300, provenance ecrite)
    `-- end_to_end/                  le demonstrateur de bout en bout

`data/` ne contient que des donnees locales : la base SQLite (`data/commander.db`, ignoree par git), le dossier d'execution des commandes (`data/workspace/`, ignore aussi) et les traces des missions reelles deja menees (thumbnail, clip, document du serveur).

## Cycle d'utilisation (mode assiste, par defaut)

    commander project-create "Mon app" -d "Description"
    commander objective-add 1 "..." ; commander constraint-add 1 "..." ; commander budget-set 1 5
    commander plan 1 ; commander plan-accept 1               # le plan reste EN ATTENTE jusqu'a ta validation
    commander producer-add muse --kind muse --capabilities code,redaction
    commander auth-request 1 envoyer_mission:muse ; commander auth-decide 1 approve
    commander auth-request 1 executer_commande   ; commander auth-decide 2 approve
    commander task-status 1 prete ; commander mission-create 1 muse ; commander mission-run 1
    commander evaluate 1 ; commander correct 1 ; commander mission-run 1 ; commander evaluate 1
    commander deliverable 1 ; commander validate 1           # ta decision finale
    commander bilan 1 [--court]                              # bilan honnete

## Mode autorise (autonomie encadree)

    commander mode-set 1 autorise
    commander grant 1 "envoyer_mission:muse" --max-uses 10 --hours 8   # autorisation permanente, limitee
    commander autopilot 1 muse                               # envoie, verifie, corrige ; S'ARRETE avant ta validation
    commander grants 1 ; commander grant-revoke 1 ; commander mode-set 1 assiste

L'autopilot s'arrete et explique des qu'une autorisation, le budget ou la limite de tentatives manque. Il ne valide jamais.

## Production visuelle (thumbnail, clip)

    commander thumbnail "Lucia GTA 6" --titre "LUCIA IS REAL!?" --format vertical
    commander clip "petit robot bleu qui salue" --duree 10 --format vertical
    commander clip "..." --sans-muse                 # brief pret pour Google Flow
    commander thumbnail "..." --mission 3 --dossier data/muse-work   # reprendre et verifier

Les deux commandes choisissent le producteur dans le registre des capacites reelles des modules
(`production/thumbnail.py`, `production/clip.py`), jamais sur une capacite supposee : Muse pour
l'image ; pour la video, Muse une seule fois (generation bloquee compte/region, verifie le
2026-12-23) puis les routes prouvees sans API (Google Flow, Kaggle), qui recoivent un brief a
traiter a la main. Kiro n'est jamais choisi : code seulement.

La mission est ecrite dans `data/muse-work/mission-<n>/` (`MISSION.md`, `brief.json`), le
producteur y depose son livrable puis le fichier `DONE`. La commande attend (`--attendre`,
600 s par defaut, `0` pour deposer et rendre la main), verifie mecaniquement (dimensions,
taille, titre lu par OCR, logos ; duree, dimensions et pistes par ffprobe) et rend un verdict
avec ses raisons. Un refus ecrit `CORRECTION.md`. Sans livrable, aucun verdict n'est rendu :
la mission reste sur place et se reprend avec `--mission <n> --dossier <racine>`.

## Lecture web verifiee (affirmations)

    commander auth-request 1 acceder_web ; commander auth-decide 1 approve
    commander recherche-verifier livrable.json --projet 1

Un livrable de recherche est un JSON : `{"affirmations": [{"texte": ..., "url": ..., "citation": ...}]}`.
Chaque citation est rechargee depuis sa source et comparee mot pour mot (casse et espaces libres,
accents comptes). Six issues, aucune invention : `verifiee`, `introuvable`, `citation_trop_courte`
(moins de 20 caracteres), `texte_masque` (la citation ne vit que dans du texte cache),
`contenu_suspect` (la citation est une instruction adressee a une IA) et `source_inaccessible`.
Une page n'est lue qu'une fois par livrable.

Les protections viennent de la v0.6.1 et ne sont pas negociables : http/https seulement, pas
d'identifiants dans l'URL, adresses privees, locales et de metadonnees cloud refusees
(127.0.0.1, 10.x, 172.16.x, 192.168.x, 169.254.169.254, ::1, 0.0.0.0, 100.64.x, la forme
decimale 2130706433) et revalidees a CHAQUE redirection, redirections limitees a 5, taille
5 Mo, duree maximale, types de contenu autorises. `AI_COMMANDER_WEB_ALLOW` et
`AI_COMMANDER_WEB_DENY` restreignent les domaines. Le texte masque d'une page
(`display:none`, `hidden`, `aria-hidden`, police a 0) n'est jamais lu comme du contenu.
Chaque lecture est journalisee (hote et chemin, jamais la requete, qui peut porter un jeton).

Le critere `citations_verifiees` fait le meme travail pendant une evaluation et exige la meme
permission : sans elle, le critere est « non verifiable » et AUCUNE requete ne part. Limite
assumee : l'adresse est verifiee avant la connexion, donc un DNS maitrise peut changer la
reponse entre-temps (DNS rebinding) ; un pare-feu sortant reste la vraie protection.

## Catalogue de modeles et prix reels

`commander modeles` liste les fournisseurs et leurs modeles depuis un instantane du catalogue
hermes-agent : `src/ai_commander/integrations/model-catalog.json`, copie a l'identique du 2027-01-02,
MIT, Copyright (c) 2025 Nous Research (provenance, date et licence dans `MODEL-CATALOG.md`, a cote).
L'entree marquee `defaut` est signalee. `commander modele-choisir <id>` fixe le modele ; un
identifiant inconnu est refuse, avec les identifiants proches. Le choix est enregistre en base et
survit d'une execution a l'autre.

Cet instantane est une liste de noms, pas une verite vivante : il ne dit ni prix, ni taille de
contexte, ni capacite declaree. Les prix viennent d'ailleurs : de l'API OpenRouter
(`/api/v1/models`), lue par la passerelle web, donc derriere la permission `acceder_web` et avec
ses protections (SSRF, redirections, taille, duree). La lecture est explicite, jamais automatique :

    commander modeles-rafraichir <projet>          # lit les prix, les met en cache avec leur date
    commander modeles-prix [--modele <id>] [--tous]

Les prix sont convertis en prix par million de jetons (entree et sortie) et alimentent la table
utilisee par le calcul de cout : `Commander.current_prices()` renvoie les prix du modele choisi
quand ils sont en cache, sinon ceux de `.env`.

Gratuit et inconnu ne se confondent jamais. Un modele que le fournisseur publie a 0 est **gratuit** :
c'est un prix connu, il est marque comme tel (colonne `free`), il s'affiche « gratuit », et il ne
declenche pas l'approbation du cout inconnu. Un modele sans prix publie reste a **cout inconnu** :
la regle du cout inconnu s'applique avant l'appel. Un modele sans prix n'est jamais suppose gratuit.
Les modeles gratuits d'OpenRouter sont limites en debit (de l'ordre de 50 requetes par jour sans
credit achete) : une reponse 429 le dit clairement au lieu d'echouer en silence.

## Orchestrateur multi-modeles

Un modele du catalogue n'est pas qu'une base de prix : il est appele. Les identifiants de
l'instantane sont servis par OpenRouter (`https://openrouter.ai/api/v1/chat/completions`, API
compatible OpenAI), avec la cle `OPENROUTER_API_KEY` de `.env`. Cette cle n'apparait ni dans le
journal, ni dans une erreur : un echec ne rapporte que le statut HTTP et le corps du fournisseur.

Le choix le plus precis gagne, et rien d'autre ne decide :

    commander modele-choisir <id>              # choix global
    commander modele-projet <projet> <id>      # pour un projet
    commander modele-tache <tache> <id>        # pour une tache : il l'emporte sur le projet
    commander modele-effectif --projet 1       # qui est appele, et d'ou vient ce choix

Deux taches d'un meme projet peuvent donc partir sur deux modeles differents. `--aucun` retire un
choix et fait retomber sur le suivant. Sans aucun choix, `AI_COMMANDER_PROVIDER` reprend la main :
Anthropic et Gemini fonctionnent exactement comme avant.

Un modele absent de l'instantane s'enregistre a la main, avec ce que tu sais de lui :

    commander modele-ajouter mon-fournisseur/mon-modele --prix-entree 0.5 --prix-sortie 1.5 --outils
    commander modele-retirer mon-fournisseur/mon-modele

Les prix et le support des outils sont facultatifs : sans prix, le modele reste a cout inconnu et la
regle s'applique ; sans support declare, il est « inconnu » et refuse sur une tache qui exige des
outils. `--gratuit` declare un modele gratuit (prix 0 connus, aucune approbation) : c'est une
declaration explicite, distincte d'un prix a 0 laisse « non renseigne ». Il est marque comme enregistre a la main, distinct de l'instantane, et se choisit comme les
autres. Un fournisseur sans client ici est refuse, et un identifiant deja dans l'instantane aussi.

Le cout se calcule avec les prix en cache de ce modele. Un modele sans prix en cache n'emprunte pas
ceux de `.env` (ils decrivent un autre fournisseur) : son cout est inconnu, la regle du cout
inconnu s'applique avant l'appel, et la depense est enregistree comme inconnue, jamais comme zero.

Le budget se verifie avant l'appel, sur une borne haute : entree estimee au nombre de mots du brief,
sortie au plafond demande, avec les prix du modele effectif. Un modele cher sur une tache a petit
budget est refuse sans qu'aucun appel ne parte, comme pour la discussion et la planification.

Une tache qui declare le critere `outils` exige un modele dont le support des appels d'outils est
etabli par les prix en cache : sinon la mission est refusee au lancement, avec la raison.
`commander modeles --outils` filtre la liste sur ce critere, et `--outils` sur une commande de
choix refuse un modele qui ne le remplit pas.

## Memoire (6 categories : session, projet, preferences, strategique, documentaire, contexte)

    commander memory-add projet "Le client veut du noir et blanc" --project 1 --reliability verifie --topic style
    commander memory-add preferences "Reponses courtes" --durable
    commander memory-list [--scope projet] [--project 1] [--all] ; commander memory-show 3
    commander memory-recall "ecran" --project 1
    commander memory-correct 3 "texte corrige" ; commander memory-obsolete 3 ; commander memory-delete 3
    commander memory-conflicts ; commander memory-purge

Les secrets (cles, mots de passe) sont refuses. Les lecons strategiques s'ajoutent toutes seules, mais seulement apres une validation qui a demande des corrections ou un blocage.

## Contexte emotionnel (ton et detail uniquement)

    commander context "Ca m'enerve, c'est urgent" --project 1 [--no-save]
    commander context-correct 5 neutre            # corriger ou supprimer un indice

Indices prudents avec niveau de confiance, memorises 4 h par defaut (24 h au plus), sans citer le message. Ne change jamais permissions, modes ni controles.

## Mode chat (n'importe quelle langue)

    commander chat 1 "je veux une app pour apprendre les lettres"   # un tour
    commander chat 1                                                # conversation interactive
    commander chat-confirm 1 ; commander chat-cancel 1              # appliquer ou jeter la proposition
    commander chat-sessions 1 ; commander chat-show 1               # conversations et historique

Tu parles normalement, dans ta langue (francais, arabe, darija, amazigh, anglais...) : la reponse
arrive dans la meme langue. La conversation voit le projet, ses taches, ses producteurs, ses
autorisations, son budget, son mode et la memoire pertinente.

Ce qu'elle peut proposer : ajouter un objectif, une contrainte, une tache, demander un plan,
creer une mission, demander une autorisation, arreter tout. Une proposition n'est JAMAIS executee
dans le tour : elle attend `chat-confirm`. `chat-cancel` la jette.

Ce qu'elle ne peut jamais faire, meme si tu le demandes : valider une tache, approuver ou refuser
une autorisation, changer de mode, changer le budget, lever l'arret d'urgence, accepter un plan,
creer une autorisation permanente. Ces verbes sont refuses avant d'atteindre le CORE, et la
commande a taper t'est donnee a la place.

Chaque tour appelle le modele : si les prix ne sont pas renseignes dans `.env`, la regle
`cout_inconnu` s'applique (un avertissement, puis blocage jusqu'a ton approbation, qui vaut 24 h
par defaut, reglable avec `AI_COMMANDER_COST_APPROVAL_HOURS`).

## Langue de l'interface

Les messages de la CLI suivent la langue de la conversation en cours du projet, francais par
defaut. Commence une conversation en arabe et `commander show`, `commander bilan` et les
messages d'erreur de ce projet passent en arabe ; en anglais, ils passent en anglais. Le
changement est immediat dans le mode interactif (`commander chat 1`).

Langues traduites : francais, anglais, arabe (la darija `ary` est servie par l'arabe). Un autre
code (`zgh`, `es`...) retombe sur le francais : la conversation, elle, reste dans ta langue
puisque c'est le modele qui la choisit, pas le catalogue. Ajouter une langue = ajouter une
colonne dans `src/ai_commander/i18n.py` ; un test verifie qu'aucune cle ne manque.

Deux limites assumees : les faits stockes en base (rapport d'evaluation, journal, memoire) restent
en francais, une donnee enregistree ne change pas de langue apres coup ; et `commander context`
(lecture du ton) garde son lexique francais.

## Criteres d'acceptation

    contient: <texte> | min_mots: <n> | python_valide | executer_ok | fichier: <chemin>
    sources_min: <n> | citations_verifiees | outils
Toute autre ligne = critere libre (ton jugement).

## Autres commandes
`stop` / `resume` (arret d'urgence), `cost`, `resources`, `log`, `show`, `missions`, `producers`.
Voir `docs/ARCHITECTURE.md` (limites connues) et `docs/ROADMAP.md`.

## Exemple concret, de bout en bout

Un cas execute sur ce depot, base neuve, pas un exemple invente : un projet « Application educative », budget 10, un producteur simule, une tache avec trois criteres. Les commandes sont celles que tu tapes, les sorties sont celles du programme.

    commander project-create "Application educative" -d "Apprendre les lettres aux enfants"
    Projet #1 cree : Application educative

    commander objective-add 1 "Un premier ecran fonctionnel"
    Objectif ajoute.

    commander constraint-add 1 "Budget limite"
    Contrainte ajoutee.

    commander budget-set 1 10
    Budget defini : 10.0

    commander task-add 1 "Rediger les exigences" -c "contient: public cible; contient: ecrans; min_mots: 5"
    Tache #1 creee (prerequis : aucun)

    commander producer-add producteur-simule --kind simulated --capabilities redaction,code --cost 0.5
    Producteur #1 declare : producteur-simule (simulated)
    Autorisation d'envoi a demander : envoyer_mission:producteur-simule

    commander auth-request 1 envoyer_mission:producteur-simule
    Autorisation #1 demandee : envoyer_mission:producteur-simule (en attente)

    commander auth-decide 1 approve
    Autorisation #1 : approuvee

    commander task-status 1 prete
    Tache #1 -> prete

    commander mission-create 1 producteur-simule
    Mission #1 creee (statut : prete)

    commander mission-run 1
    Livrable v1 recu. Il n'est PAS verifie : lance « commander evaluate 1 ».

    commander evaluate 1
    Evaluation du livrable v1 : echec
      [OK]    Livrable non vide - 5 mot(s)
      [OK]    contient: public cible - present
      [ECHEC] contient: ecrans - « ecrans » est absent du livrable
      [OK]    min_mots: 5 - 5 mot(s), minimum 5
    Le producteur annoncait un succes : NON confirme par les controles.

    commander correct 1
    Correction preparee (tentative 2). Relance : commander mission-run 1

    commander mission-run 1
    Livrable v2 recu. Il n'est PAS verifie : lance « commander evaluate 1 ».

    commander evaluate 1
    Evaluation du livrable v2 : controles_reussis
      [OK]    Livrable non vide - 12 mot(s)
      [OK]    contient: public cible - present
      [OK]    contient: ecrans - present
      [OK]    min_mots: 5 - 12 mot(s), minimum 5
    Annonce de succes coherente avec les controles effectues.

    commander deliverable 1
    --- Livrable v2 ---
    Livrable simule.
    - public cible
    - ecrans
    mot mot mot mot mot

    commander validate 1
    Tache #1 validee.

    commander bilan 1
    === Bilan : Application educative ===
    Etat : realise (toutes les taches validees par l'utilisateur)
    Taches : 1 validee(s) | 0 a valider | 0 en cours | 0 bloquee(s) | 0 non demarree(s)
    Budget : 10.0000 | depense : 1.0000 (couts estimes inclus)

    #1 Rediger les exigences  [validee]
        demande : mission #1 -> producteur-simule | envoye : 2 envoi(s) | retourne : 2 livrable(s)
        controle automatique : valide_utilisateur
        reste a faire : termine (valide par l'utilisateur)

    Rappel : « controle » = criteres automatiques ; seule ta validation fait passer une tache a « validee ».

Ce qui vient de se passer, dans l'ordre : la demande devient un projet avec un budget ; la tache nait avec trois criteres ; l'autorisation d'envoi est demandee puis approuvee ; la mission produit un livrable ; l'evaluation trouve un ecart et contredit l'annonce de succes du producteur ; la correction reprend uniquement cet ecart ; la deuxieme evaluation passe ; toi seul valides ; le bilan separe ce qui a ete envoye, retourne, controle et valide.

### Le meme trajet en une commande, sans cle API

`commander demo` rejoue cette chaine avec un LLM factice (plan ecrit d'avance) et un producteur simule qui rate volontairement sa premiere tentative. Les approbations y sont simulees, la base est en memoire. Extrait de la sortie, sur la tache qui demande du code :

    === Etape 6 - Verification ===
    Evaluation du livrable v1 : echec
      [OK]    Livrable non vide - 1 mot(s)
      [ECHEC] python_valide - Erreur de syntaxe ligne 1 : '(' was never closed
      [ECHEC] executer_ok - code de sortie 1 : SyntaxError: '(' was never closed
      [ECHEC] contient: bonjour - « bonjour » est absent du livrable
    Le producteur annoncait un succes : NON confirme par les controles.

    === Etape 7 - Correction proposee a partir des ecarts observes ===
    Evaluation du livrable v2 : controles_reussis
      [OK]    Livrable non vide - 3 mot(s)
      [OK]    python_valide - syntaxe Python valide
      [OK]    executer_ok - code de sortie 0 (0.01s)
      [OK]    contient: bonjour - present
    Annonce de succes coherente avec les controles effectues.

Pour un vrai producteur, remplace `producteur-simule` par un producteur `llm` (cle Anthropic ou Gemini dans `.env`), `kiro` ou `muse`, et demande l'autorisation `envoyer_mission:<son nom>`.

## Comment fonctionne le coeur

Une demande suit toujours le meme trajet, et chaque etape a son garde-fou. Aucun raccourci n'existe dans le code.

1. **La demande devient un projet.** `project-create` cree le projet, puis les objectifs, les contraintes et le budget. Garde-fou : un budget negatif est refuse ; un budget non defini veut dire « aucune verification de cout », pas « gratuit ».
2. **Le projet devient un plan.** `plan` envoie la description, les objectifs, les contraintes et la memoire pertinente au LLM. La reponse est traitee comme une donnee non fiable : JSON strict, 15 taches au plus, 8 criteres au plus par tache, dependances uniquement vers des taches placees avant. Le plan est garde en attente dans les reglages (`plan:<projet>`), rien n'est cree. `plan-accept` cree les taches, `plan-reject` le jette. Garde-fou : un plan invalide leve une erreur et rien n'est enregistre ; la memoire envoyee au modele est annotee comme donnee, pas comme instruction. La planification coute de l'argent : le budget est verifie avant l'appel, avec une borne haute (entree estimee + plafond de sortie), et le modele n'est pas appele si elle depasse.
3. **Le plan devient des taches.** Chaque tache a un titre, des criteres et des prerequis. Une tache ne peut passer « prete » que si tous ses prerequis sont « validee » : sinon `DependencyError`.
4. **L'autorisation.** Avant tout envoi, l'action `envoyer_mission:<producteur>` doit etre autorisee. Refus par defaut : sans decision explicite valable, rien ne part, et le refus est journalise. Une approbation ne vaut plus autorisation permanente : elle couvre `AI_COMMANDER_AUTH_APPROVAL_HOURS` heures (24 par defaut), puis il faut la redonner ; elle se liste (`auth-list`) avec son etat et se retire (`auth-revoke`). Un refus, lui, ne se perime pas.
5. **La tache devient une mission.** `mission-create` fige un brief (nom du projet, description, objectifs, contraintes, tache, criteres). `mission-run` verifie alors, dans cet ordre : arret d'urgence, permission, limite de 3 tentatives, budget (depense + cout estime du producteur <= budget). Puis l'adaptateur envoie et le livrable est stocke avec sa version, egale au numero de tentative, et l'annonce de succes du producteur.
6. **Le livrable est evalue.** `evaluate` lance le controle « livrable non vide » puis chaque critere. `executer_ok` passe par le bac a sable, dans un dossier neuf par livrable, pour qu'aucun fichier residuel d'une autre mission ne puisse masquer un livrable incomplet. Le rapport compare l'annonce du producteur aux controles reellement effectues et liste a part ce qui demande ton jugement. Aucun statut ne dit « certifie ».
7. **Un echec devient une correction.** `correct` n'est possible qu'apres un `echec`, et le brief de correction ne contient que les ecarts constates. Nouvelle tentative sur la meme mission, compteur +1. A 3 tentatives, la mission passe « bloquee » et une lecon strategique est enregistree.
8. **La correction devient une validation.** Seulement par toi : `validate`. La tache doit etre « a_verifier » (`--force` passe outre, et c'est trace). Cela cree une evaluation « valide_utilisateur » et, si plus d'une tentative a ete necessaire, une lecon en memoire.
9. **Le tout devient un bilan.** `bilan` separe ce qui est demande, envoye, retourne, controle et valide par toi, puis ce qui reste, avec l'action suivante. Il signale les blocages (autorisation en attente, plan non valide, budget a 80 %, mission en erreur) et ce qui est impossible en l'etat (budget epuise, tentatives epuisees, prerequis bloque).

Tout l'etat vit dans une base SQLite unique (`data/commander.db`) : projets, objectifs, contraintes, taches et dependances, autorisations, journal, producteurs, missions, livrables, evaluations, consommation, reglages, memoire, autorisations permanentes. Les migrations sont additives et une copie de sauvegarde est faite avant toute migration.

### Les garde-fous, etape par etape

| Garde-fou | Ou il s'applique | Ce qu'il fait |
|---|---|---|
| Refus par defaut | toute action protegee | sans decision explicite encore valable (ou autorisation permanente active en mode autorise), l'action est refusee et journalisee ; une approbation expire au bout de 24 h (reglable), un refus non |
| Budget | avant chaque depense (planification, discussion, envoi d'une mission) | depense + cout estime au-dessus du budget : refus, journal, rien ne part et le modele n'est pas appele |
| Prix non configures | toute action facturee (plan, chat, producteur `llm`) | un avertissement unique, puis blocage jusqu'a approbation explicite valable 24 h (`AI_COMMANDER_COST_APPROVAL_HOURS`) : rien ne demarre sur un cout inconnu |
| Limite de tentatives | missions et corrections | 3 essais, puis mission « bloquee » et lecon enregistree |
| Arret d'urgence | missions, commandes, attente d'un producteur | `stop` bloque tout depart et interrompt l'attente ; `resume` leve l'arret |
| Memoire sans secrets | toute ecriture en memoire | motifs de cles, jetons et mots de passe refuses ; 2000 caracteres au plus ; lecon apprise seulement apres correction ou blocage |
| Evaluation honnete | chaque livrable | l'annonce du producteur est comparee aux controles ; le jugement humain est liste a part |
| Bac a sable | execution de code | isolation bubblewrap obligatoire : `/usr` en lecture seule, seul le dossier de travail visible, pas de reseau ; sans `bwrap` fonctionnel l'execution est refusee, sans repli. En plus : liste blanche (python3), pas de shell, options `-c` et `-m` refusees, chemins bornes au dossier, limites CPU / memoire / taille de fichier, delai de 10 s |
| Autopilot sans validation | mode autorise | enchaine envoi, verification et correction dans le perimetre, s'arrete des qu'une autorisation, le budget ou la limite manque, et ne valide jamais |
| Contexte emotionnel isole | analyse du ton | n'importe ni le CORE ni les autorisations (un test le verifie) ; indice temporaire, 4 h par defaut, 24 h au plus |

## Tableaux de reference

### Modules

| Paquet | Role | Fichiers cles |
|---|---|---|
| `core/` | regles, etats, autorisations, budget, arret, journal | `commander.py`, `models.py`, `criteria.py` |
| `intelligence/` | proposer un plan, verifier un livrable, dire la verite sur l'avancement | `planner.py`, `evaluation.py`, `reporting.py` |
| `orchestration/` | derouler une mission : brief, envoi, collecte, correction, autopilot | `mission_engine.py` |
| `producers/` | declarer un producteur et lui parler | `registry.py`, `adapters.py` |
| `execution/` | executer du code sans lui donner les cles | `sandbox.py`, `command_gateway.py` |
| `memory/` | garder le projet en SQLite et se souvenir utilement | `project_store.py`, `memory_service.py` |
| `knowledge/` | lire un PDF, une image, une fiche, avec verification | `pdf_reader.py`, `images.py`, `fiche.py` |
| `production/` | missions visuelles (thumbnail, clip) briefees et verifiees | `thumbnail.py`, `clip.py` |
| `integrations/` | appels aux modeles de langage, catalogue de modeles et prix reels | `llm.py`, `model_catalog.py`, `web.py` |
| `config/` | configuration par `.env` | `settings.py` |
| `interfaces/` | ligne de commande et serveur de test local | `cli/main.py`, `server/app.py` |

### Modes d'autonomie

| Mode | Autorisations utilisees | Ce que le moteur peut faire seul | Ce qu'il ne fait jamais |
|---|---|---|---|
| `assiste` (defaut) | seulement les decisions explicites encore valables, action par action (une approbation couvre 24 h) | envoyer une mission autorisee, executer une commande autorisee | changer de mode, valider une tache, ignorer un refus |
| `autorise` | les autorisations permanentes actives, par categorie, avec limite d'utilisations et duree facultative | enchainer envoi, verification et correction dans le perimetre (`autopilot`) | valider a ta place, ignorer un refus explicite, continuer sans autorisation |

Ordre de decision pour une action protegee :

1. une decision explicite encore valable sur cette action l'emporte, y compris un refus (une approbation expire au bout de 24 h par defaut, `AI_COMMANDER_AUTH_APPROVAL_HOURS` ; un refus ne se perime pas) ;
2. sinon, en mode `autorise` seulement, une autorisation permanente active peut la couvrir (non revoquee, non expiree, utilisations restantes) et consomme une utilisation ;
3. sinon, refus.

Une autorisation revoquee ne redevient jamais une approbation : la revocation retire la decision, elle ne la retourne pas en refus, et le defaut s'applique.

### Permissions

| Permission | Ce qu'elle couvre | Remarque |
|---|---|---|
| `envoyer_mission:<producteur>` | envoyer une mission a ce producteur | `<producteur>` est le nom declare (`muse`, `kiro`...) ; `envoyer_mission:*` couvre tous les producteurs |
| `executer_commande` | lancer une commande dans le bac a sable | utilisee par le critere `executer_ok` |
| `acceder_web` | lire une page web pour verifier une affirmation | http/https seulement ; adresses privees, locales et de metadonnees cloud refusees, revalidees a chaque redirection |
| `cout_inconnu` | une action facturee quand les prix ne sont pas renseignes | demandee une seule fois ; sans approbation explicite, rien ne demarre. Une approbation expire au bout de 24 h (reglable), un refus non |

Une autorisation accordee (n'importe laquelle) est bornee dans le temps, visible et revocable :

| Commande | Ce qu'elle fait |
|---|---|
| `auth-list <projet>` | liste les autorisations avec leur etat reel : `active`, `expiree`, `refusee`, `en_attente`, `revoquee`, et la date d'expiration |
| `auth-revoke <autorisation>` | retire une autorisation (accordee ou en attente) : elle ne couvre plus rien, l'histoire reste au journal |

La duree d'une approbation se regle avec `AI_COMMANDER_AUTH_APPROVAL_HOURS` (heures, 24 par defaut) ; une valeur absente, nulle, negative ou illisible garde 24 heures.

### Etats d'une tache

| Etat | Sens | Qui le pose |
|---|---|---|
| `a_preparer` | creee, pas encore lancee | creation (plan accepte ou `task-add`) |
| `prete` | peut recevoir une mission, prerequis valides | toi (`task-status`) |
| `resultat_recu` | un livrable est revenu, non verifie | moteur de mission |
| `a_verifier` | controle passe ou partiel, attend ta decision | moteur de verification |
| `a_corriger` | au moins un critere en echec | moteur de verification |
| `validee` | validee par toi | toi (`validate`) |
| `bloquee` | limite de tentatives atteinte | moteur de mission |
| `annulee` | abandonnee | toi |

### Etats d'une mission

| Etat | Sens |
|---|---|
| `prete` | creee, pas encore envoyee |
| `envoyee` | partie chez le producteur, tentative en cours |
| `resultat_recu` | livrable revenu, non verifie |
| `a_verifier` | controle passe, attend ta decision |
| `a_corriger` | au moins un critere en echec |
| `validee` | validee par toi |
| `bloquee` | limite de tentatives atteinte |
| `annulee` | abandonnee |
| `erreur` | le producteur a echoue, une relance reste possible |

### Statuts d'une evaluation

| Statut | Sens |
|---|---|
| `echec` | au moins un controle en echec |
| `controles_reussis` | tous les criteres verifiables passent |
| `examen_partiel` | une partie verifiee, une partie non verifiable ou laissee a ton jugement |
| `non_verifiable` | aucun critere verifiable, ou aucun critere |
| `valide_utilisateur` | pose par ta validation, jamais par le moteur |
| `non_examine` | defini dans le modele, pas produit par le moteur de verification |

### Types de criteres reconnus

| Ecriture | Ce qui est verifie | Automatique |
|---|---|---|
| `contient: <texte>` | le texte est present dans le livrable, sans tenir compte de la casse | oui |
| `min_mots: <n>` | au moins n mots | oui |
| `python_valide` | syntaxe Python valide, fichier par fichier en livrable multi-fichiers | oui |
| `executer_ok` | le code s'execute sans erreur, dans un dossier neuf, et exige `executer_commande` | oui, avec permission |
| `fichier: <chemin>` | le livrable multi-fichiers contient ce fichier | oui |
| `sources_min: <n>` | le livrable de recherche cite au moins n domaines distincts | oui |
| `citations_verifiees` | chaque citation est rechargee depuis sa source et retrouvee mot pour mot ; exige `acceder_web` | oui, avec permission |
| `outils` | la tache exige des appels d'outils : le modele choisi doit les supporter (prix en cache), sinon la mission est refusee au lancement | oui |
| toute autre ligne | rien n'est calcule : jugement humain, liste a part dans le rapport | non |

Un critere par ligne ou separes par `;`. Un tiret ou une puce en debut de ligne est ignore.

### Commandes de la CLI

Projet et taches :

| Commande | Ce qu'elle fait |
|---|---|
| `project-create <nom> -d <description>` | cree un projet |
| `projects` | liste les projets |
| `objective-add <projet> <texte>` | ajoute un objectif |
| `constraint-add <projet> <texte>` | ajoute une contrainte |
| `budget-set <projet> <montant>` | fixe le budget, verifie avant chaque envoi |
| `task-add <projet> <titre> -c <criteres> --depends 1,2` | ajoute une tache a la main |
| `task-status <tache> <etat>` | change l'etat d'une tache |
| `ready <projet>` | taches a preparer dont les prerequis sont valides |
| `validate <tache> [--force]` | valide une tache verifiee, ta decision finale |
| `show <projet>` | etat complet d'un projet |
| `log <projet>` | journal du projet |

Plan :

| Commande | Ce qu'elle fait |
|---|---|
| `plan <projet>` | demande un plan au LLM, le garde en attente |
| `plan-show <projet>` | affiche le plan en attente |
| `plan-accept <projet>` | accepte le plan et cree les taches |
| `plan-reject <projet>` | refuse le plan en attente |

Producteurs et missions :

| Commande | Ce qu'elle fait |
|---|---|
| `producer-add <nom> --kind <type> --capabilities a,b --cost <estimation>` | declare un producteur (`simulated`, `llm`, `kiro`, `muse`) |
| `producers` | liste les producteurs |
| `mission-create <tache> <producteur>` | cree une mission pour une tache prete |
| `mission-run <mission>` | envoie la mission et collecte le livrable |
| `evaluate <mission>` | verifie le dernier livrable |
| `correct <mission>` | prepare une correction apres un echec |
| `deliverable <mission>` | affiche le dernier livrable |
| `missions <projet>` | liste les missions |
| `recherche-verifier <livrable> --projet <n>` | recharge chaque source d'un livrable de recherche et compare les citations (permission `acceder_web`) |
| `cost <projet>` | couts et consommation par producteur, et cout par mission (ce qui n'appartient a aucune mission est liste a part) |
| `resources [capacite]` | compare les producteurs sur des faits observes |
| `thumbnail <sujet> --titre <titre> [--format] [--logos] [--attendre] [--mission]` | mission thumbnail : producteur, brief, attente, verdict |
| `clip <sujet> [--duree] [--format] [--audio] [--sans-muse] [--attendre] [--mission]` | mission clip : producteur, brief, attente, verdict |

Modeles et prix :

| Commande | Ce qu'elle fait |
|---|---|
| `modeles [--fournisseur <nom>] [--outils]` | liste les fournisseurs et leurs modeles (instantane), marque le defaut, le choix, « gratuit » et les prix deja en cache ; `--outils` ne garde que les modeles dont les outils sont etablis |
| `modele-choisir <id> [--outils]` | choisit le modele global ; un identifiant inconnu est refuse avec les proches |
| `modele-projet <projet> <id> [--aucun] [--outils]` | modele d'un projet : les taches sans choix propre l'utilisent |
| `modele-tache <tache> <id> [--aucun] [--outils]` | modele d'une tache : il l'emporte sur le projet |
| `modele-effectif --projet <id> \| --tache <id>` | modele qui s'applique, sa portee, ses prix et son support des outils |
| `modele-ajouter <id> [--fournisseur] [--prix-entree] [--prix-sortie] [--outils\|--sans-outils] [--gratuit]` | enregistre a la main un modele hors instantane |
| `modele-retirer <id>` | retire un modele enregistre a la main |
| `modeles-prix [--modele <id>] [--tous]` | prix en cache (par million de jetons) et leur date de recuperation |
| `modeles-rafraichir <projet>` | lit les prix chez OpenRouter et les met en cache (permission `acceder_web`, lecture explicite) |

Autorisations, modes, arret :

| Commande | Ce qu'elle fait |
|---|---|
| `auth-request <projet> <action>` | demande une autorisation |
| `auth-decide <autorisation> approve\|deny` | approuve ou refuse (une approbation couvre 24 h par defaut) |
| `auth-list <projet>` | liste les autorisations et leur etat reel (active, expiree, refusee, en attente, revoquee) |
| `auth-revoke <autorisation>` | retire une autorisation, accordee ou en attente |
| `mode-set <projet> assiste\|autorise` | change le mode d'autonomie |
| `mode-show <projet>` | affiche le mode |
| `grant <projet> <categorie> --max-uses <n> --hours <n>` | autorisation permanente, avec limite d'utilisations et duree facultative |
| `grants <projet>` | liste les autorisations permanentes avec leur etat (active, expiree, epuisee, revoquee) |
| `grant-revoke <autorisation>` | revoque une autorisation permanente |
| `autopilot <tache> <producteur>` | mode autorise : enchaine envoi, verification, correction, sans jamais valider |
| `stop` | arret d'urgence |
| `resume` | leve l'arret d'urgence |

Memoire :

| Commande | Ce qu'elle fait |
|---|---|
| `memory-add <categorie> <texte> [--project] [--topic] [--reliability] [--durable]` | memorise un element, refuse les secrets |
| `memory-list [--scope] [--project] [--all]` | liste la memoire |
| `memory-show <element>` | detail d'un element (provenance, fiabilite, dates) |
| `memory-recall <mots> [--project]` | elements utiles a un contexte |
| `memory-correct <element> <texte>` | corrige un element |
| `memory-obsolete <element>` | marque un element comme depasse |
| `memory-delete <element>` | supprime un element |
| `memory-purge` | supprime ou archive les elements expires |
| `memory-conflicts [--project]` | informations contradictoires a arbitrer |

Contexte, bilan, demonstration :

| Commande | Ce qu'elle fait |
|---|---|
| `chat <projet> [message] [--session] [--new]` | conversation dans ta langue ; sans message : mode interactif |
| `chat-confirm <conversation>` | applique la proposition en attente |
| `chat-cancel <conversation>` | jette la proposition en attente |
| `chat-show <conversation>` | historique d'une conversation |
| `chat-sessions <projet>` | liste les conversations du projet |
| `context <texte> [--project] [--no-save]` | indices de ton prudents, sans toucher aux permissions |
| `context-correct <element> <etat>` | corrige ou supprime un indice |
| `bilan <projet> [--court]` | bilan honnete : ce qui est fait, ce qui reste, ce qui bloque |
| `demo` | chaine complete sans cle API |

## Valider depuis le telephone (application Android)

L'app Android vit dans `android/`. Elle consomme l'API HTTP (`docs/API-HTTP.md`)
et ne fait qu'une chose : valider les taches qui attendent une decision. Elle ne
peut rien desserrer : ni autorisation, ni budget, ni mode, ni plan, ni reprise
apres l'arret d'urgence.

![Reglages de l'app](docs/captures/android-reglages.jpg)

![File vide](docs/captures/android-file-vide.jpg)

### Installer l'app Android

De quoi tu as besoin : un telephone Android 8.0 ou plus (API 26), l'adresse
publique du serveur AI Commander (celle du proxy qui termine le TLS) et un
jeton.

**1. Recuperer l'APK.** Deux chemins, au choix.

- Par GitHub Actions, sans rien installer sur ta machine : onglet « Actions »
  du depot, workflow « APK Android (debug) », dernier run vert sur `main`,
  artefact `ai-commander-debug-apk` en bas de page. Le telecharger et le
  dezipper : on obtient `app-debug.apk`.
- En local, avec un JDK 17 :

  ```bash
  cd android
  ./gradlew assembleDebug
  # APK : android/app/build/outputs/apk/debug/app-debug.apk
  ```

**2. L'installer sur le telephone.** Transferer `app-debug.apk` (cable, Drive,
message a soi-meme), puis l'ouvrir depuis le telephone. Android demande
d'autoriser l'installation depuis cette source : c'est un reglage par
application source, pas un reglage global. Accepter, installer, ouvrir.

**3. Creer le jeton sur le serveur.** Sur la machine qui heberge AI Commander :

```bash
cd Agent-Commander
PYTHONPATH=src python3 -m ai_commander.interfaces.server.api token-create --name telephone
```

Le jeton s'affiche **une seule fois** : la base ne garde qu'une empreinte
SHA-256 et un prefixe court, il ne peut pas etre retrouve ensuite. Copie-le
tout de suite. Perdu, ou telephone perdu : `api token-revoke --id N`, puis on
en cree un autre. Le scope `run` couvre `read` ; l'app n'a besoin que de ces
deux-la.

**4. Renseigner l'app.** Au premier lancement, l'ecran « Reglages » s'ouvre :

- **Adresse du serveur** : celle du proxy, par exemple
  `https://commander.example.com`. Sans schema, `https://` est ajoute.
- **Jeton** : celui de l'etape 3.
- **Tester la connexion** appelle `/api/v1/health` et affiche la version du
  serveur et l'etat de l'arret d'urgence. C'est le moyen le plus rapide de voir
  si l'adresse, le proxy et le jeton sont bons.
- **Enregistrer** : l'app garde le jeton chiffre (AES/GCM) dans ses preferences
  privees ; la cle vit dans le magasin de cles Android, pas dans les preferences.

La file s'affiche ensuite toute seule. Une verification en arriere-plan passe
toutes les 15 minutes (WorkManager, sans Firebase) et previent quand le nombre
de taches a valider change ; Android peut espacer cette verification quand le
telephone dort.

**5. Deux choses a savoir avant de s'en servir.**

- L'APK est un APK de **debug** : il n'est pas signe pour le Play Store et
  Android affiche l'avertissement habituel. C'est normal pour un usage
  personnel ; un APK de release demanderait une cle de signature et ne
  s'installerait pas a cote sans desinstallation.
- **HTTPS en pratique, pas en option.** L'API ecoute en clair sur 127.0.0.1 et
  le TLS est termine par le proxy devant (voir `docs/API-HTTP.md`). En `https`,
  le jeton et les livrables sont chiffres en transit. Le `http://` n'est accepte
  que pour une adresse locale ou privee (127.0.0.1, localhost, 10.x, 172.16 a
  172.31, 192.168.x) : partout ailleurs l'app refuse d'enregistrer l'adresse et
  aucune requete ne part.

Le detail de l'ecran de validation, des notifications et de la structure du
code est dans `android/README.md`.

## Ce que le projet ne fait pas

- Il ne produit pas les livrables lui-meme. Il delegue a un producteur (LLM, Kiro, Muse, ou le producteur simule des tests). Sans producteur accessible, il ne livre rien.
- L'execution de code demande Linux avec bubblewrap installe. Elle tourne alors sous `bwrap` : `/usr` en lecture seule, seul le dossier de travail visible, pas de reseau, pas de session. Si `bwrap` est absent ou ne demarre pas (espace de noms non privilegie bloque par AppArmor, par exemple), l'execution est refusee : le projet ne se rabat jamais sur une execution sans isolation. Ce n'est pas une machine virtuelle pour autant, le noyau reste partage, et la liste blanche se limite a `python3`.
- Kiro est lance avec `--trust-all-tools` : ses outils ne sont pas bornes par le bac a sable d'AI COMMANDER. Le controle repose sur la machine cloud pilotee et sur l'autorisation `envoyer_mission:kiro`.
- L'arret d'urgence interrompt l'attente d'un producteur par fichiers (Muse), pas un appel Kiro deja en cours.
- L'execution chez un producteur externe n'est pas observable : on voit l'envoi et le retour, pas ce qu'il fait entre les deux.
- Une evaluation ne prouve pas la qualite. Elle verifie des criteres explicites ; tout le reste est signale comme jugement humain, et aucun statut ne dit « certifie ».
- Le rappel de memoire n'utilise pas d'embeddings (aucune dependance) : mots communs, projet, recence, fiabilite. Il peut manquer un element pertinent. L'archivage ne produit pas de resume automatique.
- Le contexte emotionnel est un lexique francais : il se trompe, ne comprend pas les formulations negatives, et ne change que le ton et le detail.
- Les prix ne sont pas devines : tant que `AI_COMMANDER_PRICE_IN` et `AI_COMMANDER_PRICE_OUT` ne sont pas renseignes dans `.env`, le cout d'une action facturee est inconnu. Un avertissement unique est ecrit, puis l'action est bloquee jusqu'a une approbation explicite (`cout_inconnu`) qui expire au bout de 24 heures et se renouvelle en reapprouvant. Cette duree se regle avec `AI_COMMANDER_COST_APPROVAL_HOURS` (heures, 24 par defaut) ; une valeur absente, nulle, negative ou illisible garde 24 heures, pour qu'une variable mal remplie ne desactive pas la regle. Les tokens peuvent etre des estimations (nombre de mots), signalees comme telles. Le cout Kiro n'est pas expose par son CLI. Le controle de budget avant un appel facture est une borne haute (entree estimee au nombre de mots, sortie au plafond demande) : il peut refuser un appel qui aurait coute moins, jamais laisser passer un appel qui depasse.
- Sans ta validation, rien n'est valide : une tache peut rester indefiniment « a verifier ».
- Le serveur local n'a ni authentification, ni HTTPS, ni file d'attente, ni multi-utilisateur ; il n'ecoute que sur 127.0.0.1 et perd les inventaires au redemarrage.
- Il ne genere pas de video IA. La generation video de Muse est bloquee pour ce compte et cette region (verifie le 2026-12-12, reteste les 2026-12-19 et 2026-12-23) : il sait briefer, tenter une fois, refuser de mentir et proposer une alternative, pas livrer un clip tout seul.
- Il n'y a pas d'automatisation planifiee, pas de repartition de charge, pas de FastAPI, pas de PostgreSQL, pas d'interface web : le mode chat vit dans le terminal. L'API HTTP et l'app Android existent depuis la v0.13 (`docs/API-HTTP.md`, `android/`) et restent des surfaces de lecture et de validation. C'est une decision, pas un oubli (voir `docs/ROADMAP.md`).

## Signer les commits

Les commits sont signes avec l'auteur `hakkrak10-crypto <hakkrak10@gmail.com>`. Ajoutez un trailer `Co-authored-by` pour chaque agent qui a contribue, par exemple `Co-authored-by: Instinct Agent <agent@instinct.com>`. Le hook avertit si le trailer manque, sans bloquer ni l'ajouter : attribuez seulement les contributions reelles. Activez la configuration locale du depot avec `./scripts/setup-git.sh`.
