"""Bilan honnete d'un projet (prompt « Consolidation », section 4.8).

Distingue ce qui est : prevu, demande, envoye, retourne, controle, valide par l'utilisateur,
et ce qui reste. Rien n'est present comme « certifie » : un controle automatique n'est pas une
validation, et l'execution chez un producteur externe n'est pas observable (seulement l'envoi
et le retour).
"""
from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.models import AuthDecision, MissionStatus, TaskStatus
from ai_commander.orchestration.mission_engine import DEFAULT_MAX_ATTEMPTS


def _next_action(commander: Commander, task, mission, evaluation) -> str:
    unmet = commander.unmet_dependencies(task)
    if task.status == TaskStatus.VALIDEE:
        return i18n.t("reste_termine")
    if task.status == TaskStatus.ANNULEE:
        return i18n.t("reste_annulee")
    if task.status == TaskStatus.BLOQUEE or (mission and mission.status == MissionStatus.BLOQUEE):
        return i18n.t("reste_bloquee")
    if task.status == TaskStatus.A_PREPARER:
        return (i18n.t("reste_attend_prerequis", manquants=unmet) if unmet
                else i18n.t("reste_prete_a_lancer", tache=task.id))
    if task.status == TaskStatus.PRETE:
        if mission is None:
            return i18n.t("reste_creer_mission", tache=task.id)
        if mission.status == MissionStatus.ERREUR:
            return i18n.t("reste_producteur_erreur", mission=mission.id)
        return i18n.t("reste_envoyer", mission=mission.id)
    if task.status == TaskStatus.RESULTAT_RECU:
        return i18n.t("reste_verifier", mission=mission.id)
    if task.status == TaskStatus.A_CORRIGER:
        return i18n.t("reste_corriger", mission=mission.id)
    if task.status == TaskStatus.A_VERIFIER:
        humans = evaluation.report.get("jugement_humain", []) if evaluation else []
        extra = i18n.t("reste_valider_extra", liste=" | ".join(humans)) if humans else ""
        return i18n.t("reste_valider", mission=mission.id, tache=task.id, extra=extra)
    return i18n.t("reste_a_examiner")


def build_bilan(commander: Commander, project_id: int, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> dict:
    store = commander.store
    summary = commander.summary(project_id)
    project = summary["projet"]
    tasks = []
    counts = {"valide": 0, "a_valider": 0, "en_cours": 0, "bloque": 0, "non_demarre": 0}
    for t in summary["taches"]:
        mission = store.latest_mission_for_task(t.id)
        deliverables = store.list_deliverables(mission.id) if mission else []
        evaluation = store.latest_evaluation_for_mission(mission.id) if mission else None
        producer = store.get_producer(mission.producer_id).name if mission else None
        tasks.append({
            "id": t.id, "titre": t.title, "statut": t.status.value,
            "demande": (i18n.t("detail_mission_producteur", mission=mission.id, producteur=producer)
                        if mission else i18n.t("detail_non_demandee")),
            "envoye": (i18n.t("detail_envois", n=mission.attempt)
                       if mission and mission.attempt else i18n.t("detail_jamais_envoye")),
            "retourne": (i18n.t("detail_livrables", n=len(deliverables))
                         if deliverables else i18n.t("detail_aucun_livrable")),
            "controle": evaluation.status.value if evaluation else i18n.t("detail_non_controle"),
            "reste": _next_action(commander, t, mission, evaluation),
        })
        if t.status == TaskStatus.VALIDEE:
            counts["valide"] += 1
        elif t.status == TaskStatus.A_VERIFIER:
            counts["a_valider"] += 1
        elif t.status in (TaskStatus.BLOQUEE, TaskStatus.ANNULEE) or (mission and mission.status == MissionStatus.BLOQUEE):
            counts["bloque"] += 1
        elif t.status == TaskStatus.A_PREPARER:
            counts["non_demarre"] += 1
        else:
            counts["en_cours"] += 1

    blockers: list[str] = []
    impossible: list[str] = []
    status_by_id = {t.id: t.status for t in summary["taches"]}
    remaining = [t for t in summary["taches"] if t.status not in (TaskStatus.VALIDEE, TaskStatus.ANNULEE)]
    if commander.is_stopped():
        blockers.append(i18n.t("blocage_arret"))
    if store.get_setting(f"plan:{project_id}") is not None:
        blockers.append(i18n.t("blocage_plan"))
    for a in store.list_authorizations(project_id):
        if a.decision == AuthDecision.EN_ATTENTE:
            blockers.append(i18n.t("blocage_autorisation", action=a.action, id=a.id))
    budget, spent = summary["budget"], summary["depense"]
    if budget is not None and remaining:
        if spent >= budget:
            impossible.append(i18n.t("impossible_budget",
                                     depense=f"{spent:.4f}", budget=f"{budget:.4f}"))
        elif spent >= 0.8 * budget:
            blockers.append(i18n.t("blocage_budget_80", pct=f"{100 * spent / budget:.0f}",
                                   depense=f"{spent:.4f}", budget=f"{budget:.4f}"))
    for m in summary["missions"]:
        if m.status == MissionStatus.BLOQUEE:
            impossible.append(i18n.t("impossible_mission_bloquee", mission=m.id, tentatives=m.attempt))
        elif m.status == MissionStatus.ERREUR:
            blockers.append(i18n.t("blocage_mission_erreur", mission=m.id))
        elif status_by_id.get(m.task_id) == TaskStatus.A_CORRIGER and m.attempt >= max_attempts:
            impossible.append(i18n.t("impossible_limite", mission=m.id, max=max_attempts))
    for t in summary["taches"]:
        if t.status == TaskStatus.A_PREPARER:
            dead = [d for d in t.depends_on if status_by_id.get(d) in (TaskStatus.BLOQUEE, TaskStatus.ANNULEE)]
            if dead:
                impossible.append(i18n.t("impossible_prerequis", tache=t.id, manquants=dead))
    if remaining and not store.list_producers():
        blockers.append(i18n.t("blocage_aucun_producteur"))

    if not summary["taches"]:
        state = i18n.t("etat_non_demarre")
    elif counts["valide"] == len(summary["taches"]):
        state = i18n.t("etat_realise")
    elif impossible:
        state = i18n.t("etat_impossible")
    elif counts["bloque"]:
        state = i18n.t("etat_bloque")
    elif counts["a_valider"] and not counts["en_cours"] and not counts["non_demarre"]:
        state = i18n.t("etat_a_valider")
    else:
        state = i18n.t("etat_en_cours")
    return {"projet": project.name, "etat": state, "compteurs": counts, "taches": tasks,
            "blocages": blockers, "impossible": impossible, "budget": budget, "depense": spent}


def render_bilan(bilan: dict, short: bool = False) -> str:
    c = bilan["compteurs"]
    lines = [
        i18n.t("bilan_titre", projet=bilan["projet"]),
        i18n.t("bilan_etat", etat=bilan["etat"]),
        i18n.t("bilan_taches", valide=c["valide"], a_valider=c["a_valider"], en_cours=c["en_cours"],
               bloque=c["bloque"], non_demarre=c["non_demarre"]),
    ]
    budget = i18n.t("budget_aucun") if bilan["budget"] is None else f"{bilan['budget']:.4f}"
    lines.append(i18n.t("bilan_budget", budget=budget, depense=f"{bilan['depense']:.4f}"))
    if bilan["impossible"]:
        lines.append(i18n.t("bilan_impossible"))
        lines += [f"  ! {x}" for x in bilan["impossible"]]
    if bilan["blocages"]:
        lines.append(i18n.t("bilan_attention"))
        lines += [f"  - {x}" for x in bilan["blocages"]]
    todo = [t for t in bilan["taches"] if t["statut"] != "validee"]
    if short:
        lines.append(i18n.t("bilan_prochaines"))
        lines += [f"  #{t['id']} {t['reste']}" for t in todo[:3]] or [i18n.t("bilan_aucune_action")]
        return "\n".join(lines)
    for t in bilan["taches"]:
        lines.append(i18n.t("bilan_tache_titre", id=t["id"], titre=t["titre"], statut=t["statut"]))
        lines.append(i18n.t("bilan_tache_detail", demande=t["demande"], envoye=t["envoye"],
                            retourne=t["retourne"]))
        lines.append(i18n.t("bilan_tache_controle", controle=t["controle"]))
        lines.append(i18n.t("bilan_tache_reste", reste=t["reste"]))
    lines.append(i18n.t("bilan_rappel"))
    return "\n".join(lines)
