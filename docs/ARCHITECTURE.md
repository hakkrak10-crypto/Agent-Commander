# Correspondance specification / prompt de consolidation -> code (v0.12)

| Besoin | Code |
|--------|------|
| CORE : regles, autorisations, modes, budget, arret d'urgence | `core/commander.py`, `core/errors.py` |
| Planification (strategie + taches, memoire pertinente en donnees) | `intelligence/planner.py` |
| Missions, tentatives, budget, autopilot (mode autorise) | `orchestration/mission_engine.py` |
| Registre et adaptateurs : simulated, llm (Anthropic/Gemini), kiro, muse | `producers/`, `integrations/llm.py` |
| Execution controlee (liste blanche, reseau coupe, dossier par livrable) | `execution/sandbox.py`, `execution/command_gateway.py` |
| Verification (criteres automatiques, multi-fichier, jamais « certifie ») | `intelligence/evaluation.py`, `core/criteria.py`, `core/multifile.py` |
| Memoire intelligente (6 categories, provenance, fiabilite, expiration) | `memory/memory_service.py`, `memory/project_store.py` |
| Contexte emotionnel (module ISOLE, ton et detail seulement) | `intelligence/context_engine.py` |
| Bilan honnete et detection des blocages | `intelligence/reporting.py` |
| Comparaison des producteurs (faits + niveau de preuve) | `intelligence/resource_intelligence.py` |
| Interface terminal et demonstrateur | `interfaces/cli/main.py`, `interfaces/cli/demo.py` |

## Regles d'architecture
- Le CORE ne contient aucun code propre a un fournisseur (adaptateurs dans `producers/`).
- Toute execution passe par la passerelle (arret d'urgence + permission + journal).
- Permissions : refus par defaut. Une decision explicite l'emporte toujours (y compris un refus).
  Mode « assiste » (defaut) : aucune autorisation permanente n'est utilisee.
  Mode « autorise » : des autorisations permanentes par categorie, avec limite d'utilisations, couvrent
  les actions ordinaires ; l'autopilot s'arrete des qu'elles manquent et NE VALIDE JAMAIS.
- Le contexte emotionnel n'importe ni le CORE ni les autorisations (verifie par un test) : il ne peut
  modifier aucune permission, aucun mode, aucune regle de securite.
- La memoire n'enregistre jamais de secret ; les etats contextuels expirent (4 h par defaut, 24 h max).
- Migrations de base : additives seulement, avec copie de sauvegarde automatique avant migration.

## Permissions utilisees
`envoyer_mission:<producteur>`, `executer_commande`. Categories permanentes : mêmes noms, `*` final = joker.

## Limites connues (honnetes)
- Kiro est lance avec `--trust-all-tools` : ses outils ne sont pas limites par le bac a sable d'AI COMMANDER.
  Le controle repose sur la machine cloud pilotee par Muse et sur l'autorisation `envoyer_mission:kiro`.
- Le rappel de memoire n'utilise pas d'embeddings (aucune dependance) : mots communs + projet + recence + fiabilite.
- L'archivage ne produit pas de resume automatique.
- Le contexte emotionnel est un lexique francais prudent : il se trompe, d'ou les niveaux de confiance.
- L'arret d'urgence interrompt l'attente de Muse mais pas un appel Kiro deja en cours.
