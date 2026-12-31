"""Intelligence des ressources : compare les producteurs sur des donnees observees (spec 13).

Aucune ponderation universelle : le module presente des faits et leur niveau de preuve,
il ne declare pas qu'un producteur est « le meilleur ».
"""
from ai_commander.memory.project_store import ProjectStore

MIN_SAMPLE = 3  # en dessous, l'echantillon est juge trop faible


def producer_report(store: ProjectStore, capability: str | None = None) -> list[dict]:
    rows = []
    for p in store.list_producers():
        if capability and capability not in p.capabilities:
            continue
        stats = store.producer_stats(p.id)
        by = stats["by_status"]
        passed = by.get("controles_reussis", 0) + by.get("valide_utilisateur", 0)
        failed = by.get("echec", 0)
        decided = passed + failed
        if decided == 0:
            evidence = "inconnue"
        elif decided < MIN_SAMPLE:
            evidence = "observee (echantillon faible)"
        else:
            evidence = "observee"
        rows.append({
            "producteur": p.name,
            "capacites": p.capabilities,
            "tentatives": stats["attempts"],
            "reussites": passed,
            "echecs": failed,
            "cout_total": stats["cost"],
            "cout_par_reussite": (stats["cost"] / passed) if passed else None,
            "cout_estime_par_appel": p.est_cost_per_call,
            "preuve": evidence,
        })
    rows.sort(key=lambda r: (r["cout_par_reussite"] is None, r["cout_par_reussite"] or 0, r["producteur"]))
    return rows


def render_report(rows: list[dict]) -> str:
    if not rows:
        return "Aucun producteur correspondant."
    lines = []
    for r in rows:
        cps = "n/a" if r["cout_par_reussite"] is None else f"{r['cout_par_reussite']:.4f}"
        lines.append(
            f"{r['producteur']} [{', '.join(r['capacites']) or 'aucune capacite declaree'}]\n"
            f"    tentatives {r['tentatives']} | reussites {r['reussites']} | echecs {r['echecs']} | "
            f"cout total {r['cout_total']:.4f} | cout par reussite {cps}\n"
            f"    cout estime par appel {r['cout_estime_par_appel']:.4f} (estimation) | niveau de preuve : {r['preuve']}"
        )
    return "\n".join(lines)
