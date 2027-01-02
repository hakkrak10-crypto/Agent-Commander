# Fixtures des tests

`ORBIS300_guide_test.pdf` est le **vrai** guide d'exploitation ORBIS-300 (v4.2,
2 octobre 2026, 7 pages), fourni par l'utilisateur le 2 janvier 2027.

Il est ici parce que deux tests de `tests/unit/test_external_tools.py` en
dependent pour verifier l'appel gere a `pdftotext` (7 pages de texte natif, port
`7430` present). Avant la v0.14, ces tests le cherchaient **hors du depot**
(`parents[3]`) : verts sur la machine d'origine, rouges partout ailleurs, y
compris en CI. Une fixture de test vit dans le depot.

Question ouverte, a trancher avec l'utilisateur : ce document peut-il rester
public dans un depot public, ou faut-il le remplacer par une fixture synthetique
de meme forme (7 pages, port `7430`) ? Tant que la reponse n'est pas donnee, il
reste tel quel, et le test se saute proprement si le fichier disparait.
