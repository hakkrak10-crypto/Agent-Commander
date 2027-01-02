"""Recherche VERIFIEE : un producteur affirme, AI COMMANDER recharge la source et controle la citation.

Livrable attendu (JSON) :
  {"affirmations": [{"texte": "...", "url": "https://...", "citation": "phrase copiee de la page"}]}
Pour chaque affirmation, la page est recuperee par la passerelle web (permission « acceder_web »), lue
(texte VISIBLE seulement) et la citation doit s'y trouver mot pour mot. Une citation absente, trop courte,
tiree d'un texte masque ou d'une instruction piegee n'est jamais acceptee.

Porter depuis la v0.6.1 : la lecture des pages passe maintenant par knowledge/web_pages.py
(texte visible + fragments masques) et le PDF par le lecteur interne, au lieu de
intelligence/readers.py qui n'existe plus.
"""
import json
import re
import urllib.parse

from ai_commander.core.errors import FetchError, KnowledgeError
from ai_commander.integrations.web import WebGateway
from ai_commander.knowledge.fiche import norm, scan_injection
from ai_commander.knowledge.web_pages import read_page

MAX_CLAIMS = 30
MIN_CITATION = 20


def parse_claims(content: str) -> list[dict]:
    m = re.search(r"```(?:json)?\s*\n(.*?)```", content, re.S)
    text = m.group(1) if m else content
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise KnowledgeError(f"Livrable de recherche invalide (JSON) : {exc.msg}") from exc
    claims = data.get("affirmations") if isinstance(data, dict) else data
    if not isinstance(claims, list) or not claims:
        raise KnowledgeError("Le livrable doit contenir une liste « affirmations » non vide")
    if len(claims) > MAX_CLAIMS:
        raise KnowledgeError(f"Trop d'affirmations ({len(claims)} > {MAX_CLAIMS})")
    out = []
    for c in claims:
        if not isinstance(c, dict):
            raise KnowledgeError("Chaque affirmation doit etre un objet {texte, url, citation}")
        out.append({"texte": str(c.get("texte", "")).strip(), "url": str(c.get("url", "")).strip(),
                    "citation": str(c.get("citation", "")).strip()})
    return out


def domains(claims: list[dict]) -> set[str]:
    return {(urllib.parse.urlsplit(c["url"]).hostname or "").lower() for c in claims if c["url"]} - {""}


def verify_claims(content: str, web: WebGateway, project_id: int | None) -> dict:
    claims = parse_claims(content)
    cache: dict[str, object] = {}
    results = []
    for claim in claims:
        res = {"url": claim["url"], "texte": claim["texte"][:80]}
        results.append(res)
        if len(claim["citation"]) < MIN_CITATION:
            res["statut"] = "citation_trop_courte"
            continue
        if claim["url"] not in cache:
            try:
                fetched = web.fetch(claim["url"], project_id)
                cache[claim["url"]] = read_page(claim["url"], fetched.body, fetched.content_type)
            except FetchError as exc:
                cache[claim["url"]] = str(exc)
            except KnowledgeError as exc:
                cache[claim["url"]] = str(exc)
        page = cache[claim["url"]]
        if isinstance(page, str):
            res["statut"], res["detail"] = "source_inaccessible", page
            continue
        c = norm(claim["citation"])
        visible = " ".join(norm(u) for u in page.units)
        if c in visible:
            flagged = [norm(line) for _, line in scan_injection(page.visible_text)]
            res["statut"] = "contenu_suspect" if any(c in fl or fl in c for fl in flagged) else "verifiee"
        elif any(c in norm(h) for h in page.hidden):
            res["statut"] = "texte_masque"
            res["detail"] = "la citation ne figure que dans du texte masque de la page"
        else:
            res["statut"] = "introuvable"
            res["detail"] = "la citation n'existe pas dans la page recuperee"
    counts: dict[str, int] = {}
    for r in results:
        counts[r["statut"]] = counts.get(r["statut"], 0) + 1
    ok = counts.get("verifiee", 0) == len(results)
    return {"ok": ok, "resultats": results, "par_statut": counts,
            "resume": f"{counts.get('verifiee', 0)}/{len(results)} citation(s) verifiee(s)" +
                      ("" if ok else " ; " + ", ".join(f"{v} {k}" for k, v in counts.items() if k != "verifiee"))}
