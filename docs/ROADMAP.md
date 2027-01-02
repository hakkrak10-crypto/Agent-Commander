# Ce qui reste a faire (apres la v0.12)

1. Test reel avec une cle Anthropic : `commander plan`, un producteur `llm`, comparaison avec Gemini (`commander resources`).
2. Provoquer un vrai echec avec un vrai producteur (critere impossible) pour tester `correct` et `autopilot`.
3. Isolation forte de Kiro et de l'execution de code long (compte dedie ou conteneur) si les missions s'allongent.
4. Prix reels dans `.env` (AI_COMMANDER_PRICE_IN / _OUT) pour des couts LLM reels.
5. Interface : une page mobile installable existe depuis la v0.13 (`interfaces/server/static`, API HTTP dans `interfaces/server/api.py`, voir `docs/API-HTTP.md`). FastAPI et PostgreSQL restent inutiles : decision de l'utilisateur.
