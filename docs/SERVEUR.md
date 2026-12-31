# AI COMMANDER — premier serveur de test local (v0.9)

## Lancer (une commande)

```bash
cd Agent-Commander
PYTHONPATH=src python3 -m ai_commander.interfaces.server
# puis ouvrir http://127.0.0.1:8765/
```

Port autre : `--port 9000` ou variable `AI_COMMANDER_SERVER_PORT`.
Producteur simule (sans appel Gemini, pour essayer l'interface) :
`AI_COMMANDER_SERVER_PRODUCER=simulated`.
Ctrl+C pour arreter proprement.

## Ce que c'est

- Bibliotheque standard Python uniquement (`http.server`), aucune
  dependance lourde. Ecoute **127.0.0.1 uniquement** : rien n'est expose
  sur le reseau, aucun tunnel, aucun deploiement.
- Page web en francais : envoyer un PDF, voir l'inventaire de lecture
  (pages, mots, images, pages-schema, quarantaine), poser une question,
  voir la reponse avec page + citation **verifiee mot pour mot** par
  Commander, ou « non precise ».
- Circuit reel : Commander lit le PDF (`knowledge/`) -> le producteur
  Gemini repond (cle dans le coffre Muse via le connecteur, jamais
  dans le code) -> Commander verifie la citation mecaniquement avant
  de la montrer. Une citation inventee est marquee non verifiee.
  Le contenu du PDF est une donnee, jamais une instruction :
  l'instruction piegee part en quarantaine.

## API JSON

| Methode | Adresse | Role |
|---|---|---|
| GET | `/api/health` | etat, version, producteur |
| POST | `/api/documents` | upload PDF (multipart `file`, ou corps brut + en-tete `X-Filename`) -> inventaire 201 |
| GET | `/api/documents/<id>` | inventaire d'un document depose |
| POST | `/api/questions` | `{"document_id": "...", "question": "..."}` -> reponse + page + citation + `citation_verifiee` |

Erreurs toujours en JSON `{"erreur": "..."}`, jamais de stack trace.

## Securite de test, des le depart

- Limite d'upload : 20 Mio, rejet propre au-dela (413).
- Signature `%PDF-` exigee : un non-PDF est rejete (415).
- Nom de fichier assaini ; le fichier est stocke sous un identifiant
  genere dans `data/server-documents/`, jamais sous un chemin fourni.
- Identifiant de document valide par expression reguliere : aucun
  chemin arbitraire, aucune traversee de repertoire.
- Question limitee a 500 caracteres. Aucune cle dans le code ni dans
  les reponses. Journal sans contenu de document.

## Ce que ce n'est PAS encore (liste honnete vers un vrai serveur)

- Pas d'authentification ni de comptes : qui peut atteindre le port
  peut l'utiliser — c'est pour cela qu'il n'ecoute que 127.0.0.1.
- Pas de HTTPS, pas de domaine, pas d'hebergement.
- Pas de file d'attente : une question longue occupe un fil ; pas de
  limite de debit ni de budget producteur.
- Pas multi-utilisateur ; documents en memoire + disque local, perdus
  au redemarrage (inventaire), pas de base de donnees ni de sauvegarde.
- Producteur Muse toujours par echange de fichiers, ici seulement ;
  sur un vrai serveur, producteurs portables = Gemini et Kiro.
- Gros documents : au-dela de ~48 000 caracteres, seuls les morceaux
  les plus pertinents partent au producteur (`contexte_partiel: true`)
  — la fiche automatique par morceaux fusionnee reste a construire.

Prochaine etape proposee : fiche automatique par morceaux fusionnee
(texte + images) sur un guide inconnu, puis seulement ensuite parler
d'hebergement reel (auth, HTTPS, file, budget).
