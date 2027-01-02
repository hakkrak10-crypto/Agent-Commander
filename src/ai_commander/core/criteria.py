"""Criteres d'acceptation : petit langage verifiable automatiquement.

Un critere par ligne (ou separes par « ; ») :
  contient: <mot>      le livrable doit contenir ce texte
  min_mots: <n>        au moins n mots
  python_valide        le code Python du livrable est syntaxiquement valide
  executer_ok          le code s'execute sans erreur (exige l'autorisation executer_commande)
  fichier: <chemin>    le livrable multi-fichiers contient ce fichier
  sources_min: <n>     au moins n domaines distincts cites dans le livrable de recherche
  citations_verifiees  chaque citation est rechargee depuis sa source (permission acceder_web)
  outils               la tache exige des appels d'outils : le modele choisi doit les supporter
Toute autre ligne est un critere libre : il demande un jugement humain.
"""
import re
from dataclasses import dataclass


@dataclass
class Criterion:
    kind: str  # contient | min_mots | python_valide | executer_ok | fichier
    #           | sources_min | citations_verifiees | outils | humain
    arg: str
    raw: str


def parse_criteria(text: str) -> list[Criterion]:
    out: list[Criterion] = []
    for raw in re.split(r"[\n;]", text or ""):
        raw = raw.strip().lstrip("-\u2022").strip()
        if not raw:
            continue
        m = re.match(r"^contient\s*:\s*(.+)$", raw, re.I)
        if m:
            out.append(Criterion("contient", m.group(1).strip(), raw))
            continue
        m = re.match(r"^min_mots\s*:\s*(\d+)$", raw, re.I)
        if m:
            out.append(Criterion("min_mots", m.group(1), raw))
            continue
        m = re.match(r"^fichier\s*:\s*(.+)$", raw, re.I)
        if m:
            out.append(Criterion("fichier", m.group(1).strip(), raw))
            continue
        m = re.match(r"^sources_min\s*:\s*(\d+)$", raw, re.I)
        if m:
            out.append(Criterion("sources_min", m.group(1), raw))
            continue
        if raw.lower() == "citations_verifiees":
            out.append(Criterion("citations_verifiees", "", raw))
            continue
        if raw.lower() == "outils":
            out.append(Criterion("outils", "", raw))
            continue
        if raw.lower() == "python_valide":
            out.append(Criterion("python_valide", "", raw))
            continue
        if raw.lower() == "executer_ok":
            out.append(Criterion("executer_ok", "", raw))
            continue
        out.append(Criterion("humain", raw, raw))
    return out
