# Scenario de demonstration : un short pilote par AI Commander

`scripts/scenario-short.sh` cree un projet de short, ses taches, ses criteres,
et fait tourner la chaine complete : brief, producteur, livrable, controle,
refus motive, correction, nouveau controle. Il s'arrete avant la validation :
c'est la tienne, et elle se prend depuis le telephone.

Ce que la demonstration prouve : la chaine tient toute seule jusqu'au verdict,
elle refuse un livrable qui ne respecte pas les criteres, elle ne corrige que
les ecarts constates, elle separe ce qu'elle a verifie de ce qui demande ton
oeil, et elle ne valide rien a ta place.

Ce qu'elle ne prouve pas : la qualite du short. Le producteur simule ne redige
pas un vrai script, et aucun critere ne dit « certifie ».

## Lancer

Depuis la racine du depot :

    ./scripts/scenario-short.sh            # producteur simule : aucun cout, aucune cle
    ./scripts/scenario-short.sh --llm      # vrai modele : cle dans .env
    ./scripts/scenario-short.sh --aide     # rappel

Le script utilise `commander` du PATH, sinon `.venv/bin/commander`, sinon
`uv run commander`. `COMMANDER` et `PYTHON` forcent un autre choix.

## Ce que tu vois, etape par etape

1. **Le projet.** Un projet « Short Fortnite - Infinite Hours du 2 janvier
   2027 », deux objectifs, quatre contraintes, un budget de 5.
2. **Les taches, dans l'ordre.** Trois taches, chacune avec ses criteres :
   - `#1 Brief et angle du short` ;
   - `#2 Script plan par plan`, apres `#1` ;
   - `#3 Habillage et fiche de controle de format`, apres `#1`.
3. **Le producteur.** Il est declare puis liste. Un producteur simule ne
   coute rien ; il omet volontairement un element a sa premiere tentative,
   pour que le controle ait quelque chose a refuser.
4. **Les autorisations.** Le CORE demande l'autorisation d'envoyer a ce
   producteur. En mode simule, le scenario l'approuve lui-meme (aucun appel
   facture) et le dit. Avec un vrai modele, il s'arrete la et te donne la
   commande exacte : rien ne part sans ta decision.
5. **La chaine, tache par tache.** Pour chaque tache dont les prerequis sont
   valides : `task-status prete`, `mission-create` (le brief est affiche tel
   qu'il part), `mission-run`, `evaluate`. Si le controle echoue : `correct`
   puis `mission-run` puis `evaluate`, deux fois au plus.
6. **L'etat et ce qui reste.** `show`, `bilan`, puis la liste des taches qui
   attendent ta validation et les commandes du serveur.

La premiere execution s'arrete apres `#1` : `#2` et `#3` attendent sa
validation, et le script le dit au lieu de forcer.

## Les criteres sont ceux du format reel

| Point du format | Ecriture | Verifie par |
|---|---|---|
| le brief nomme son accroche, son angle, sa cible | `contient: ACCROCHE`, `contient: ANGLE`, `contient: CIBLE` | le CORE |
| le brief fait au moins 80 mots | `min_mots: 80` | le CORE |
| le script liste ses plans, leurs durees, leurs sous-titres | `contient: PLAN 01`, `contient: DUREE`, `contient: SOUS-TITRE` | le CORE |
| la fiche d'habillage traite le niveau audio, le tiers bas, les noms propres, les plans noirs | `contient: -14 LUFS`, `contient: tiers bas`, `contient: nom propre`, `contient: plan noir` | le CORE |
| 8 a 10 plans par minute | critere libre | ton jugement |
| aucun plan fige | critere libre | ton jugement |
| aucun plan noir | critere libre | ton jugement |
| sous-titres dans le tiers bas | critere libre | ton jugement |
| chaque nombre et chaque nom propre dit a l'ecran est lisible | critere libre | ton jugement |
| audio a -14 LUFS | critere libre | ton jugement |
| l'accroche tient dans les deux premieres secondes | critere libre | ton jugement |
| chaque valeur de la fiche est mesuree sur le fichier final | critere libre | ton jugement |

Les six points de format se mesurent sur le fichier video, pas sur un texte.
Le CORE ne fait pas semblant de les verifier : il les liste a part, dans le
rapport et dans l'application, et la validation reste ta decision. C'est pour
la meme raison que le scenario n'utilise pas `executer_ok` : l'execution de
code demande bubblewrap, et un critere qu'on ne peut pas faire tourner ne doit
pas bloquer la demonstration.

## Ce que tu fais a la fin

Sur la machine qui heberge AI Commander, une seule fois :

    PYTHONPATH=src python3 -m ai_commander.interfaces.server.api token-create --name telephone
    PYTHONPATH=src python3 -m ai_commander.interfaces.server.api serve --port 8770

Puis, sur le telephone, l'application Android ou la page mobile pointe sur
cette adresse : la file montre la tache, le livrable complet, les controles et
les points laisses a ton jugement. Le bouton de validation reste desactive
tant que la case « j'ai lu le livrable et ses manques » n'est pas cochee.

Ensuite, relance la meme commande : la tache suivante part. Sans telephone :
`commander validate <tache>`.

## Rejouer, repartir de zero

Relancer le script ne cree ni projet, ni tache, ni producteur, ni mission en
double : il retrouve ce qui existe et reprend ou la chaine s'est arretee.

Pour repartir de zero, il n'y a pas de commande de suppression de projet : il
faut une base neuve. `AI_COMMANDER_DB` choisit le fichier, et la base par
defaut contient tous tes projets :

    AI_COMMANDER_DB=data/scenario.db ./scripts/scenario-short.sh

## Avec un vrai modele

    # .env
    ANTHROPIC_API_KEY=...
    AI_COMMANDER_MODEL=claude-sonnet-5-5
    AI_COMMANDER_PRICE_IN=...      # prix par million de tokens, publies par le fournisseur
    AI_COMMANDER_PRICE_OUT=...

    ./scripts/scenario-short.sh --llm

Ce sont les memes commandes ; seuls le producteur declare et le contenu du
livrable changent. Deux approbations sont alors a donner, parce qu'elles
engagent de l'argent : `envoyer_mission:producteur-llm` et, si les prix ne
sont pas renseignes, `cout_inconnu`. Le scenario te donne les deux commandes
et s'arrete ; il n'approuve jamais une depense a ta place.

## Limites assumees

- Le scenario ne produit pas de video. Il pilote la redaction du brief, du
  script et de la fiche d'habillage ; le montage reste a faire.
- Chaque tache dependante attend ta validation : c'est le garde-fou du CORE,
  pas une lenteur du scenario.
- Sur `main`, le producteur se choisit par mission (`mission-create <tache>
  <producteur>`) et le modele d'un producteur `llm` est celui du `.env`. Le
  choix du modele tache par tache arrive avec la pull request de
  l'orchestrateur multi-modeles, qui n'est pas encore mergee.
