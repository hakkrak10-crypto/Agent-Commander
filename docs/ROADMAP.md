# Ce qui reste a faire (apres la v0.12)

1. Test reel avec une cle Anthropic : `commander plan`, un producteur `llm`, comparaison avec Gemini (`commander resources`).
2. Provoquer un vrai echec avec un vrai producteur (critere impossible) pour tester `correct` et `autopilot`.
3. Isolation forte de Kiro et de l'execution de code long (compte dedie ou conteneur) si les missions s'allongent.
4. Prix reels dans `.env` (AI_COMMANDER_PRICE_IN / _OUT) pour des couts LLM reels. Depuis la v0.13,
   leur absence ne passe plus inapercue : un avertissement unique, puis blocage jusqu'a approbation.
5. Mode chat : livre en v0.13 (terminal, multilingue, propositions confirmees). Demande du 1er janvier
   2027, pas commencee : une API HTTP au-dessus du coeur (auth, HTTPS, aucun verbe qui desserre une
   regle) puis une app Android Kotlin/Compose qui consomme cette API. Effort cartographie : ~9 jours
   pour l'API, ~7 pour l'app. Rien n'est code, rien n'est decide sur l'hebergement.
6. Plus tard, seulement si le besoin apparait : automatisation planifiee, repartition de charge.
   (FastAPI, PostgreSQL et modes Entreprise ne sont pas necessaires : decision de l'utilisateur.)
