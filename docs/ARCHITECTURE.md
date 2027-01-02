# Correspondance specification / prompt de consolidation -> code (v0.14)

| Besoin | Code |
|--------|------|
| CORE : regles, autorisations, modes, budget, arret d'urgence | `core/commander.py`, `core/errors.py` |
| Planification (strategie + taches, memoire pertinente en donnees) | `intelligence/planner.py` |
| Missions, tentatives, budget, autopilot (mode autorise) | `orchestration/mission_engine.py` |
| Registre et adaptateurs : simulated, llm (Anthropic/Gemini), kiro, muse | `producers/`, `integrations/llm.py` |
| Execution controlee (bubblewrap obligatoire, liste blanche, reseau coupe, dossier par livrable, plafonds processus et disque ; refusee sans bwrap) | `execution/sandbox.py`, `execution/command_gateway.py`, `docs/SPEC-BAC-A-SABLE-LIMITES.md` |
| Verification (criteres automatiques, multi-fichier, jamais « certifie ») | `intelligence/evaluation.py`, `core/criteria.py`, `core/multifile.py` |
| Memoire intelligente (6 categories, provenance, fiabilite, expiration) | `memory/memory_service.py`, `memory/project_store.py` |
| Lecture web securisee et verification des affirmations (SSRF, redirections, texte masque) | `integrations/web.py`, `intelligence/research.py`, `knowledge/web_pages.py` |
| Contexte emotionnel (module ISOLE, ton et detail seulement) | `intelligence/context_engine.py` |
| Mode chat : repond dans la langue, propose une action, ne decide rien | `intelligence/chat.py`, `interfaces/cli/main.py` |
| Prix non configures : avertissement unique puis blocage 24 h | `core/commander.py` (`ensure_known_cost`), `config/settings.py` |
| Langue de l'interface (fr, en, ar) et resolution par la conversation | `i18n.py`, `interfaces/cli/main.py` |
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
- Le mode chat ne decide rien : il repond et propose au plus une action par tour. Une proposition
  s'applique seulement par `chat-confirm`. Les verbes reserves (valider une tache, decider une
  autorisation, changer de mode ou de budget, lever l'arret, accepter un plan) sont refuses dans
  `intelligence/chat.py` avant tout appel au CORE.
- Prix non configures (`AI_COMMANDER_PRICE_IN` / `_OUT` a 0) : un avertissement unique, puis
  blocage jusqu'a approbation explicite de l'autorisation `cout_inconnu`. Aucune action facturee
  (plan, chat, producteur `llm`) ne demarre sur un cout inconnu. Un modele factice (`offline`)
  ne coute rien : son cout est connu, il vaut 0. Une approbation expire apres
  `AI_COMMANDER_COST_APPROVAL_HOURS` heures (24 par defaut, `settings.cost_approval_hours`)
  et se renouvelle en reapprouvant ; un refus ne se perime pas. Une valeur de duree absente,
  nulle ou illisible garde 24 h.
- Langue : les messages de la CLI passent par `i18n.t()` et suivent la langue de la conversation
  en cours (`i18n.resolve_language`), francais par defaut. Le CORE leve ses erreurs traduites au
  moment du `raise`, jamais dans un stockage : les faits enregistres restent en francais.
- Migrations de base : additives seulement, avec copie de sauvegarde automatique avant migration.

## Permissions utilisees
`envoyer_mission:<producteur>`, `executer_commande`. Categories permanentes : mêmes noms, `*` final = joker.

## Limites connues (honnetes)
- L'execution de code demande Linux avec bubblewrap, version 0.8 ou plus recente (option `--size` du tmpfs).
  Sans `bwrap` fonctionnel (absent, trop ancien, ou espace de noms non privilegie bloque), elle est refusee :
  aucun repli sans isolation. Sous bwrap le noyau reste partage, ce n'est pas une machine virtuelle.
- Les plafonds de processus et d'espace disque sont tenus par un chien de garde qui mesure l'arbre lance et
  le dossier visible. Ce ne sont pas des cgroups : il n'y a pas de plafond noyau par arbre (`RLIMIT_NPROC`
  compte par utilisateur, pas par arbre), pas de limite de memoire residente pour l'arbre entier, et le plafond
  disque est un seuil de coupure mesure toutes les 10 ms, pas un quota. Le detail et les limites assumees sont
  dans `docs/SPEC-BAC-A-SABLE-LIMITES.md`.
- Kiro est lance avec `--trust-all-tools` : ses outils ne sont pas limites par le bac a sable d'AI COMMANDER.
  Le controle repose sur la machine cloud pilotee par Muse et sur l'autorisation `envoyer_mission:kiro`.
- Le rappel de memoire n'utilise pas d'embeddings (aucune dependance) : mots communs + projet + recence + fiabilite.
- L'archivage ne produit pas de resume automatique.
- Le contexte emotionnel est un lexique francais prudent : il se trompe, d'ou les niveaux de confiance.
- L'arret d'urgence interrompt l'attente de Muse mais pas un appel Kiro deja en cours.
