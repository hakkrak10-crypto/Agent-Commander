# Catalogue de modeles : provenance et limites

`model-catalog.json`, dans ce dossier, n'est pas ecrit ici. C'est une copie **a l'identique**
d'un fichier publie par le depot `hermes-agent` :

- source : https://github.com/hakkrak10-crypto/hermes-agent-fork/blob/main/website/static/api/model-catalog.json
  (chemin dans le depot source : `website/static/api/model-catalog.json`) ;
- copie faite le 2027-01-02 ; le fichier source se declare lui-meme `updated_at: 2026-12-21T20:05:50Z`,
  version 1 ;
- licence : MIT, Copyright (c) 2025 Nous Research ;
- documentation de la source : https://hermes-agent.nousresearch.com/docs/reference/model-catalog

## C'est un instantane, pas une verite vivante

Le fichier ne se met pas a jour tout seul. Il ne dit **ni prix, ni taille de contexte, ni
capacite declaree** : uniquement des identifiants, quelques descriptions et l'entree marquee
`default` de chaque fournisseur. Une liste de noms, rien de plus.

Deux consequences, tenues par le code :

1. Un identifiant absent du fichier est refuse par `commander modele-choisir` : c'est un
   garde-fou contre une faute de frappe, pas une liste de ce qui existe chez le fournisseur.
   Les identifiants proches sont proposes pour la correction.
2. Les prix ne viennent jamais de ce fichier. Ils sont lus chez OpenRouter (`/api/v1/models`),
   par la passerelle web, sur demande explicite seulement (`commander modeles-rafraichir`),
   puis mis en cache en base avec leur date de recuperation. Un prix publie a 0 est un vrai prix :
   le modele est marque gratuit. Un prix absent laisse le modele a cout inconnu.

Les identifiants de ce fichier sont appelables : ils partent chez OpenRouter
(`integrations/llm.py`, `OpenRouterClient`), avec la cle `OPENROUTER_API_KEY`. Le fournisseur
« nous » de l'instantane ne change rien a cela : ses identifiants sont les memes que ceux
d'OpenRouter, et c'est OpenRouter qui les sert. Aucun autre fournisseur n'a de client ici.

Le fichier est repris tel quel : ne pas le corriger a la main. Une mise a jour se fait en
recopiant une nouvelle version de la source, avec sa date et le meme controle (`commander modeles`).

## Licence de la source

    MIT License

    Copyright (c) 2025 Nous Research

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
