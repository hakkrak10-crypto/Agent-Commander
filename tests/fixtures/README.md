# Fixtures des tests

`ORBIS300_guide_test.pdf` est le **vrai** guide d'exploitation ORBIS-300 (v4.2,
2 octobre 2026, 7 pages), fourni par l'utilisateur le 2 janvier 2027.

Il est ici parce que les tests du PDF en dependent : inventaire des pages,
appel gere a `pdftotext` (7 pages de texte natif, port `7430` present), et
quarantaine de l'instruction piegee qu'il contient. Avant la v0.14, ces tests
le cherchaient **hors du depot** (`parents[3]`) : verts sur la machine
d'origine, rouges partout ailleurs, y compris en CI. Une fixture de test vit
dans le depot.

L'utilisateur a tranche le 2 janvier 2027 : ce document reste public dans le
depot, il ne contient rien de secret. Le test se saute proprement si le fichier
disparait, pour qu'une copie partielle du depot ne casse pas la suite.
