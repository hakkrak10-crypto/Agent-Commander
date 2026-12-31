# AI COMMANDER - v0.12

Agent de gestion de projets et de production IA. Python 3.12 + bibliotheque standard (SQLite, urllib), avec une seule dependance externe : pypdf (lecture PDF).

## Installation (Linux)

    cd Agent-Commander
    uv sync                      # ou : python3 -m venv .venv && . .venv/bin/activate
    cp .env.example .env         # puis remplis les cles necessaires (Anthropic ou Gemini)

## Verifier

    uv run python -m unittest discover -s tests -t . -v      # 190 tests
    uv run commander demo                                    # chaine complete sans cle API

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
    commander grant 1 "envoyer_mission:muse" --max-uses 10   # autorisation permanente, limitee
    commander autopilot 1 muse                               # envoie, verifie, corrige ; S'ARRETE avant ta validation
    commander grants 1 ; commander grant-revoke 1 ; commander mode-set 1 assiste

L'autopilot s'arrete et explique des qu'une autorisation, le budget ou la limite de tentatives manque. Il ne valide jamais.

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

Indices prudents avec niveau de confiance, memorises 4 h maximum, sans citer le message. Ne change jamais permissions, modes ni controles.

## Criteres d'acceptation

    contient: <texte> | min_mots: <n> | python_valide | executer_ok | fichier: <chemin>
Toute autre ligne = critere libre (ton jugement).

## Autres commandes
`stop` / `resume` (arret d'urgence), `cost`, `resources`, `log`, `show`, `missions`, `producers`.
Voir `docs/ARCHITECTURE.md` (limites connues) et `docs/ROADMAP.md`.
