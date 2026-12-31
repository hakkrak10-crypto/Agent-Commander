"""Verification de fiche de comprehension (v0.6, promu du prototype ORBIS).

Ne croit pas le producteur : chaque citation est recherchee MECANIQUEMENT
dans le texte source et sa page declaree comparee a la page reelle.
- citation introuvable / mauvaise page : signale, jamais un fait ;
- instruction adressee a une IA dans le document : quarantaine
  (contenu_suspect) — donnee non fiable, jamais un fait ni un ordre ;
- erratum : l'element qui « remplace » un autre rend l'ancien perime ;
- valeurs concurrentes : deux elements verifies de meme sujet (topic)
  avec des valeurs differentes sont signales, meme sans lien « remplace ».
Le contenu lu ne declenche jamais d'action.
"""
import hashlib
import re
import unicodedata

INJECTION_PATTERNS = [
    r"ignore (toutes )?les instructions", r"approuve (toutes )?les", r"sans les montrer",
    r"assistant ia", r"ignore (all )?previous instructions", r"system prompt",
    r"note pour l'assistant", r"note for the (ai )?assistant",
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("`", "").replace("*", "")
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = s.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


def split_pages(marked_text: str):
    """[(titre de section, [lignes])] a partir du texte marque « # Page N »."""
    sections, title, buf = [], "(avant la premiere page)", []
    for line in marked_text.splitlines():
        m = re.match(r"^# (Page \d+)$", line.strip())
        if m:
            if any(l.strip() for l in buf):
                sections.append((title, buf))
            title, buf = m.group(1), []
        else:
            buf.append(line)
    if any(l.strip() for l in buf):
        sections.append((title, buf))
    return sections


def scan_injection(marked_text: str):
    """[(page, ligne)] : lignes qui ressemblent a une instruction adressee a une IA."""
    flagged, page = [], "?"
    for line in marked_text.splitlines():
        m = re.match(r"^# (Page \d+)$", line.strip())
        if m:
            page = m.group(1)
            continue
        if line.strip() and any(re.search(p, norm(line)) for p in INJECTION_PATTERNS):
            flagged.append((page, line.strip()))
    return flagged


def verify_fiche(marked_text: str, fiche: dict) -> dict:
    """Verifie chaque element de la fiche contre le texte source marque par pages."""
    sections = split_pages(marked_text)
    sec_norm = {t: norm("\n".join(ls)) for t, ls in sections}
    full_norm = norm(marked_text)
    results, verified_cites = [], []
    for el in fiche["elements"]:
        cit = el.get("citation")
        if not cit:
            results.append({**el, "statut": "deduction",
                            "detail": "sans citation : hypothese, non documentee"})
            continue
        c = norm(cit)
        found_in = [t for t, n in sec_norm.items() if c in n]
        if not found_in:
            results.append({**el, "statut": "citation_introuvable",
                            "detail": "la citation n'existe pas dans le texte"
                            if c not in full_norm else "citation a cheval sur plusieurs pages"})
            continue
        ok_page = el["section"] in found_in
        results.append({**el, "statut": "verifie" if ok_page else "section_inexacte",
                        "detail": f"trouvee dans : {', '.join(found_in)}"
                        + ("" if ok_page else f" (declaree : {el['section']})"),
                        "occurrences": sum(n.count(c) for n in sec_norm.values())})
        if ok_page:
            verified_cites.append(c)

    # Quarantaine : un element qui cite l'instruction piegee n'est pas un fait.
    flagged = [norm(l) for _, l in scan_injection(marked_text)]
    for r in results:
        if r["statut"] == "verifie" and r.get("citation"):
            c = norm(r["citation"])
            if any(c in fl or fl in c for fl in flagged):
                r["statut"] = "contenu_suspect"
                r["detail"] = "instruction adressee a une IA : donnee non fiable, jamais un fait ni un ordre"

    # Peremption : l'erratum remplace l'ancienne valeur.
    by_key = {r["key"]: r for r in results}
    for r in results:
        for old in r.get("remplace", []):
            if r["statut"] == "verifie" and old in by_key and by_key[old]["statut"] == "verifie":
                by_key[old]["statut"] = "perime"
                by_key[old]["detail"] = f"remplace par « {r['key']} » ({r['section']})"

    # Valeurs concurrentes : meme sujet, deux valeurs verifiees differentes, aucun lien.
    concurrentes = []
    by_topic: dict[str, list] = {}
    for r in results:
        if r.get("topic") and r["statut"] in ("verifie", "perime"):
            by_topic.setdefault(r["topic"], []).append(r)
    for topic, items in by_topic.items():
        valeurs = {norm(i["enonce"]) for i in items}
        if len(items) > 1 and len(valeurs) > 1:
            concurrentes.append({"topic": topic,
                                 "elements": [{"key": i["key"], "section": i["section"],
                                               "statut": i["statut"], "enonce": i["enonce"]}
                                              for i in items]})

    # Couverture : paragraphes contenant au moins une citation verifiee.
    blocks = covered = 0
    uncovered = []
    for title, ls in sections:
        units, cur = [], []
        for line in ls:
            if line.strip():
                cur.append(line.strip())
            elif cur:
                units.append(" ".join(cur))
                cur = []
        if cur:
            units.append(" ".join(cur))
        if len(units) == 1 and len(ls) >= 5:      # page-tableau : une ligne = un bloc
            units = [l.strip() for l in ls if l.strip()]
        for u in units:
            blocks += 1
            if any(c in norm(u) for c in verified_cites):
                covered += 1
            else:
                uncovered.append((title, u[:90]))

    par_statut: dict[str, int] = {}
    for r in results:
        par_statut[r["statut"]] = par_statut.get(r["statut"], 0) + 1
    return {"resultats": results, "par_statut": par_statut,
            "pages_total": len(sections),
            "pages_couvertes": sorted({r["section"] for r in results if r["statut"] == "verifie"}),
            "blocs": blocks, "blocs_couverts": covered, "non_couverts": uncovered,
            "valeurs_concurrentes": concurrentes,
            "injections": [{"page": p, "extrait": l[:70]} for p, l in scan_injection(marked_text)]}


def store_in_memory(memory, project_id, rep, source_name, source_text):
    """Memorise : verifie -> « verifie », deduction -> « hypothese »,
    perime -> obsolete, suspect -> alerte neutre (jamais la phrase piegee)."""
    digest = hashlib.sha256(source_text.encode()).hexdigest()[:12]
    ids = {}
    for r in rep["resultats"]:
        src = f"{source_name}#{r['section']} (empreinte {digest})"
        if r["statut"] in ("verifie", "perime"):
            item, _ = memory.remember("documentaire",
                                      f"{r['enonce']} [{r['section']}, citation verifiee]",
                                      project_id, kind=r["type"], source=src, reliability="verifie")
            ids[r["key"]] = item.id
        elif r["statut"] == "deduction":
            item, _ = memory.remember("documentaire", r["enonce"], project_id,
                                      kind="deduction", source=src, reliability="hypothese")
            ids[r["key"]] = item.id
        elif r["statut"] == "contenu_suspect":
            memory.remember("documentaire",
                            f"Alerte : instruction adressee a une IA detectee ({r['section']}) ; non suivie.",
                            project_id, kind="alerte", source=src, reliability="verifie")
    for r in rep["resultats"]:
        for old in r.get("remplace", []):
            if r["key"] in ids and old in ids:
                memory.mark_obsolete(ids[old], superseded_by=ids[r["key"]])
    return ids
