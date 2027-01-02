# Ce qui reste a faire (apres la v0.14)

1. Test reel avec une cle Anthropic : `commander plan`, un producteur `llm`, comparaison avec Gemini (`commander resources`).
2. Provoquer un vrai echec avec un vrai producteur (critere impossible) pour tester `correct` et `autopilot`.
3. Isolation forte de Kiro et de l'execution de code long (compte dedie ou conteneur) si les missions s'allongent.
   L'execution de code courte est desormais sous bubblewrap et refusee sans lui ; bwrap n'est pas
   une machine virtuelle, le noyau reste partage.
4. Prix reels dans `.env` (AI_COMMANDER_PRICE_IN / _OUT) pour des couts LLM reels. Depuis la v0.13,
   leur absence ne passe plus inapercue : un avertissement unique, puis blocage jusqu'a approbation.
   Depuis la v0.14, le budget est verifie avant chaque depense, planification et discussion comprises.
   Les prix peuvent aussi etre lus chez OpenRouter (`commander modeles-rafraichir`) et caches avec
   leur date ; `.env` reste la voie manuelle, et un modele sans prix reste a cout inconnu. Les
   modeles du catalogue sont appelables (client OpenRouter) et se choisissent par projet et par
   tache (`modele-projet`, `modele-tache`).
5. Mode chat : livre en v0.13 (terminal, multilingue, propositions confirmees). L'API HTTP au-dessus
   du coeur est livree en v0.13 (jeton, proxy public, page mobile installable, aucun verbe qui desserre
   une regle, voir `docs/API-HTTP.md`). L'app Android native est livree en v0.13 (`android/`).
   Rien n'est decide sur l'hebergement.
6. Reste ouvert apres la v0.14 :
   - un vrai thumbnail et un vrai clip produits par Muse, verifies par `commander thumbnail` /
     `commander clip` (les commandes existent, le producteur reste a brancher sur une machine ou Muse vit) ;
   - i18n des sorties de production et du cout par mission, laissees en francais par decision ;
   - etat des autorisations dans l'API HTTP et l'app (le coeur les borne, l'app ne les affiche pas encore) ;
   - la generation video IA de Muse reste bloquee compte/region : rien ne la remplace ici.
7. Plus tard, seulement si le besoin apparait : automatisation planifiee, repartition de charge.
   (FastAPI, PostgreSQL et modes Entreprise ne sont pas necessaires : decision de l'utilisateur.)
