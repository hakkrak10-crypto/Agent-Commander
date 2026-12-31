"""Bilan honnete d'un projet (prompt « Consolidation », section 4.8).

Distingue ce qui est : prevu, demande, envoye, retourne, controle, valide par l'utilisateur,
et ce qui reste. Rien n'est present comme « certifie » : un controle automatique n'est pas une
validation, et l'execution chez un producteur externe n'est pas observable (seulement l'envoi
et le retour).
"""
from ai_commander.core.commander import Commander
from ai_commander.core.models import AuthDecision, MissionStatus, TaskStatus
from ai_commander.orchestration.mission_engine import DEFAULT_MAX_ATTEMPTS


def _next_action(commander: Commander, task, mission, evaluation) -> str:
    unmet = commander.unmet_dependencies(task)
    if task.status == TaskStatus.VALIDEE:
        return "termine (valide par l'utilisateur)"
    if task.status == TaskStatus.ANNULEE:
        return "annulee"
    if task.status == TaskStatus.BLOQUEE or (mission and mission.status == MissionStatus.BLOQUEE):
        return "BLOQUEE : decision requise (changer de producteur, revoir le brief ou les criteres)"
    if task.status == TaskStatus.A_PREPARER:
        return f"attend la validation des taches {unmet}" if unmet else f"prete a lancer : commander task-status {task.id} prete"
    if task.status == TaskStatus.PRETE:
        if mission is None:
            return f"creer une mission : commander mission-create {task.id} <producteur>"
        if mission.status == MissionStatus.ERREUR:
            return f"le producteur a echoue : relancer (commander mission-run {mission.id}) ou changer de producteur"
        return f"envoyer : commander mission-run {mission.id}"
    if task.status == TaskStatus.RESULTAT_RECU:
        return f"verifier : commander evaluate {mission.id}"
    if task.status == TaskStatus.A_CORRIGER:
        return f"corriger : commander correct {mission.id} puis commander mission-run {mission.id}"
    if task.status == TaskStatus.A_VERIFIER:
        humans = evaluation.report.get("jugement_humain", []) if evaluation else []
        extra = f" (a juger par toi : {' | '.join(humans)})" if humans else ""
        return f"ta validation : lire le livrable (commander deliverable {mission.id}) puis commander validate {task.id}{extra}"
    return "a examiner"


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
            "demande": f"mission #{mission.id} -> {producer}" if mission else "non demandee",
            "envoye": f"{mission.attempt} envoi(s)" if mission and mission.attempt else "jamais envoye",
            "retourne": f"{len(deliverables)} livrable(s)" if deliverables else "aucun livrable",
            "controle": evaluation.status.value if evaluation else "non controle",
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
        blockers.append("Arret d'urgence actif (commander resume pour reprendre)")
    if store.get_setting(f"plan:{project_id}") is not None:
        blockers.append("Un plan propose attend ta validation (plan-accept ou plan-reject)")
    for a in store.list_authorizations(project_id):
        if a.decision == AuthDecision.EN_ATTENTE:
            blockers.append(f"Autorisation en attente de ta decision : {a.action} (auth-decide {a.id})")
    budget, spent = summary["budget"], summary["depense"]
    if budget is not None and remaining:
        if spent >= budget:
            impossible.append(f"Budget epuise ({spent:.4f} / {budget:.4f}) alors qu'il reste des taches")
        elif spent >= 0.8 * budget:
            blockers.append(f"Budget consomme a {100 * spent / budget:.0f} % ({spent:.4f} / {budget:.4f})")
    for m in summary["missions"]:
        if m.status == MissionStatus.BLOQUEE:
            impossible.append(f"Mission #{m.id} bloquee : {m.attempt} tentatives sans resultat valide")
        elif m.status == MissionStatus.ERREUR:
            blockers.append(f"Mission #{m.id} en erreur chez le producteur (relance possible)")
        elif status_by_id.get(m.task_id) == TaskStatus.A_CORRIGER and m.attempt >= max_attempts:
            impossible.append(f"Mission #{m.id} : limite de {max_attempts} tentatives atteinte, correction impossible")
    for t in summary["taches"]:
        if t.status == TaskStatus.A_PREPARER:
            dead = [d for d in t.depends_on if status_by_id.get(d) in (TaskStatus.BLOQUEE, TaskStatus.ANNULEE)]
            if dead:
                impossible.append(f"Tache #{t.id} ne peut pas demarrer : prerequis {dead} bloque(s) ou annule(s)")
    if remaining and not store.list_producers():
        blockers.append("Aucun producteur declare (commander producer-add)")

    if not summary["taches"]:
        state = "non demarre (aucune tache)"
    elif counts["valide"] == len(summary["taches"]):
        state = "realise (toutes les taches validees par l'utilisateur)"
    elif impossible:
        state = "impossible dans les conditions actuelles"
    elif counts["bloque"]:
        state = "bloque"
    elif counts["a_valider"] and not counts["en_cours"] and not counts["non_demarre"]:
        state = "a valider par l'utilisateur"
    else:
        state = "en cours"
    return {"projet": project.name, "etat": state, "compteurs": counts, "taches": tasks,
            "blocages": blockers, "impossible": impossible, "budget": budget, "depense": spent}


def render_bilan(bilan: dict, short: bool = False) -> str:
    c = bilan["compteurs"]
    lines = [
        f"=== Bilan : {bilan['projet']} ===",
        f"Etat : {bilan['etat']}",
        f"Taches : {c['valide']} validee(s) | {c['a_valider']} a valider | {c['en_cours']} en cours | "
        f"{c['bloque']} bloquee(s) | {c['non_demarre']} non demarree(s)",
    ]
    budget = "aucun" if bilan["budget"] is None else f"{bilan['budget']:.4f}"
    lines.append(f"Budget : {budget} | depense : {bilan['depense']:.4f} (couts estimes inclus)")
    if bilan["impossible"]:
        lines.append("Impossible dans les conditions actuelles :")
        lines += [f"  ! {x}" for x in bilan["impossible"]]
    if bilan["blocages"]:
        lines.append("Points d'attention :")
        lines += [f"  - {x}" for x in bilan["blocages"]]
    todo = [t for t in bilan["taches"] if t["statut"] != "validee"]
    if short:
        lines.append("Prochaines actions :")
        lines += [f"  #{t['id']} {t['reste']}" for t in todo[:3]] or ["  aucune"]
        return "\n".join(lines)
    for t in bilan["taches"]:
        lines.append(f"\n#{t['id']} {t['titre']}  [{t['statut']}]")
        lines.append(f"    demande : {t['demande']} | envoye : {t['envoye']} | retourne : {t['retourne']}")
        lines.append(f"    controle automatique : {t['controle']}")
        lines.append(f"    reste a faire : {t['reste']}")
    lines.append("\nRappel : « controle » = criteres automatiques ; seule ta validation fait passer une tache a « validee ».")
    return "\n".join(lines)
