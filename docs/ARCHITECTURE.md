# Correspondance specification / prompt de consolidation -> code (v0.14)

| Besoin | Code |
|--------|------|
| CORE : regles, autorisations, modes, budget, arret d'urgence | `core/commander.py`, `core/errors.py` |
| Planification (strategie + taches, memoire pertinente en donnees) | `intelligence/planner.py` |
| Missions, tentatives, budget, autopilot (mode autorise) | `orchestration/mission_engine.py` |
| Registre et adaptateurs : simulated, llm (Anthropic/Gemini), kiro, muse | `producers/`, `integrations/llm.py` |
| Execution controlee (bubblewrap obligatoire, liste blanche, reseau coupe, dossier par livrable ; refusee sans bwrap) | `execution/sandbox.py`, `execution/command_gateway.py` |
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
- Orchestrateur multi-modeles : un identifiant du catalogue est appele chez OpenRouter
  (`integrations/llm.py`, `OpenRouterClient`, API compatible OpenAI, cle `OPENROUTER_API_KEY`).
  Le choix le plus precis gagne : `model:task:<id>`, puis `model:project:<id>`, puis
  `model:selected` (`model_catalog.resolve_for`), et le fournisseur de `.env` quand il n'y a aucun
  choix. Il s'applique au producteur « llm », a la planification et a la discussion ; les autres
  producteurs (kiro, muse, simule) ne parlent a aucun modele et ne changent pas. Le modele se
  resout au lancement de la mission, pas a sa creation, et le journal enregistre lequel a servi.
  Gratuit et inconnu sont deux faits distincts : un prix publie a 0 marque le modele `free`
  (cout connu, 0, aucune approbation), un prix absent laisse le modele a cout inconnu (la regle
  s'applique). Aucun des deux ne se deduit de l'autre, et l'API expose `gratuit` separement de
  `prix_connu`. Le cout se calcule avec les prix en cache de CE modele : un modele sans prix
  n'emprunte pas ceux de `.env`, la regle du cout inconnu s'applique, et la depense est marquee `cost_unknown` dans
  `usage_log` pour qu'aucun total ne la presente comme un appel gratuit. Avant l'appel, le budget
  est verifie sur une borne haute (entree estimee au nombre de mots du brief et des criteres,
  sortie au plafond `LLMProducer.MAX_TOKENS`), calculee avec les prix du modele resolu : un modele
  cher sur un petit budget est refuse sans appel, comme pour la discussion et la planification.
- Modeles enregistres a la main : hors instantane et hors liste du fournisseur, dans la table
  `custom_models` (identifiant, fournisseur, prix facultatifs, support des outils facultatif).
  `modele-ajouter` / `modele-retirer`. Leurs prix declares passent avant ceux recuperes pour ce
  modele ; sans prix ils restent a cout inconnu, et sans support declare les outils sont « inconnus ».
  `--gratuit` est une declaration explicite (prix 0 connus, colonne `free`) : un prix declare a 0
  sans cette option reste « non renseigne », donc cout inconnu.
  Un fournisseur sans client est refuse, comme un identifiant deja present dans l'instantane.
- Catalogue de modeles : la liste vient d'un instantane MIT du depot hermes-agent
  (`integrations/model-catalog.json`), date et jamais mis a jour tout seul ; les prix viennent de
  l'API OpenRouter, lus par la passerelle web (permission `acceder_web`) sur demande explicite, et
  caches en base avec leur date (table `model_prices`). Aucune lecture automatique : le calcul de
  cout ne part jamais sur le reseau. Le modele choisi fixe la base de prix
  (`Commander.current_prices`), `.env` prend le relais quand ce modele n'a pas de prix en cache, et
  un modele sans prix reste a cout inconnu. Un prix publie a 0 est enregistre comme gratuit
  (`free`), distinct d'un prix absent.
- Langue : les messages de la CLI passent par `i18n.t()` et suivent la langue de la conversation
  en cours (`i18n.resolve_language`), francais par defaut. Le CORE leve ses erreurs traduites au
  moment du `raise`, jamais dans un stockage : les faits enregistres restent en francais.
- Migrations de base : additives seulement, avec copie de sauvegarde automatique avant migration.

## Permissions utilisees
`envoyer_mission:<producteur>`, `executer_commande`. Categories permanentes : mêmes noms, `*` final = joker.

## Limites connues (honnetes)
- Le catalogue de modeles est un instantane date et partiel (92 identifiants sur deux fournisseurs) :
  il sert de liste et de garde-fou contre une faute de frappe, pas d'inventaire du fournisseur.
  Les prix couvrent ce qu'OpenRouter publie : ni remises, ni cache de prompt, ni paliers.
- Un modele du catalogue est appele par la passerelle OpenRouter, avec la cle `OPENROUTER_API_KEY` :
  sans elle, un modele choisi est refuse au lancement (message explicite), et sans aucun choix les
  fournisseurs de `.env` (Anthropic, Gemini) restent la regle. Aucun autre fournisseur n'a de client
  ici : un identifiant qui ne ressortirait pas d'OpenRouter est refuse, jamais devine.
- Le routage ne fait pas d'appels d'outils : le producteur « llm » demande une completion. Le
  critere `outils` verifie que le modele choisi SAIT les porter (prix en cache), il ne les invente
  pas. Une tache qui en depend encore d'un modele sans support est refusee au depart.
- Le cout d'un modele sans prix en cache est inconnu, pas nul : il est enregistre a 0 avec le
  marqueur `cost_unknown`, et `commander cost` affiche « cout inconnu » au lieu d'un zero. Le
  budget, lui, compte ces appels pour 0 : c'est une limite connue, dite ici.
- L'execution de code demande Linux avec bubblewrap. Sans `bwrap` fonctionnel (absent, ou espace de noms
  non privilegie bloque), elle est refusee : aucun repli sans isolation. Sous bwrap le noyau reste partage,
  ce n'est pas une machine virtuelle.
- Kiro est lance avec `--trust-all-tools` : ses outils ne sont pas limites par le bac a sable d'AI COMMANDER.
  Le controle repose sur la machine cloud pilotee par Muse et sur l'autorisation `envoyer_mission:kiro`.
- Le rappel de memoire n'utilise pas d'embeddings (aucune dependance) : mots communs + projet + recence + fiabilite.
- L'archivage ne produit pas de resume automatique.
- Le contexte emotionnel est un lexique francais prudent : il se trompe, d'ou les niveaux de confiance.
- L'arret d'urgence interrompt l'attente de Muse mais pas un appel Kiro deja en cours.
