"""Conversion des objets du coeur en JSON stable pour l'API.

Aucune interpretation ici : un statut reste le statut du coeur, une evaluation
reste ce que les controles ont reellement mesure. Les « manques » sont extraits
du rapport d'evaluation, jamais devines.
"""
import os

from ai_commander.config import settings
from ai_commander.core.models import AuthDecision, TaskStatus, ValidationStatus
from ai_commander.integrations import model_catalog


def project(p) -> dict:
    return {"id": p.id, "nom": p.name, "description": p.description,
            "cree_le": p.created_at, "budget": p.budget}


def task(t) -> dict:
    return {"id": t.id, "projet_id": t.project_id, "titre": t.title,
            "criteres": t.acceptance_criteria, "statut": t.status.value,
            "prerequis": list(t.depends_on)}


def mission(m) -> dict:
    return {"id": m.id, "projet_id": m.project_id, "tache_id": m.task_id,
            "producteur_id": m.producer_id, "statut": m.status.value,
            "tentative": m.attempt, "cree_le": m.created_at}


def deliverable(d, contenu: bool = True) -> dict:
    data = {"id": d.id, "mission_id": d.mission_id, "version": d.version,
            "succes_annonce": d.claimed_success, "cree_le": d.created_at,
            "mots": len(d.content.split())}
    if contenu:
        data["contenu"] = d.content
    return data


def evaluation(e, rapport: bool = True) -> dict:
    data = {"id": e.id, "livrable_id": e.deliverable_id, "statut": e.status.value,
            "cree_le": e.created_at}
    if rapport:
        data["rapport"] = e.report
        data["manques"] = manques(e.report)
        data["resume_controles"] = resume_controles(e.report)
    return data


def authorization(a) -> dict:
    return {"id": a.id, "projet_id": a.project_id, "action": a.action,
            "decision": a.decision.value, "cree_le": a.created_at, "decide_le": a.decided_at,
            "a_decider_sur_le_serveur": a.decision == AuthDecision.EN_ATTENTE}


def grant(g) -> dict:
    return {"id": g.id, "projet_id": g.project_id, "categorie": g.category,
            "max_utilisations": g.max_uses, "utilisations": g.uses,
            "cree_le": g.created_at, "revoque_le": g.revoked_at}


def event(e: dict) -> dict:
    return {"date": e.get("created_at"), "type": e.get("kind"), "detail": e.get("detail")}


def producer(p) -> dict:
    return {"id": p.id, "nom": p.name, "genre": p.kind,
            "capacites": list(p.capabilities), "cout_estime": p.est_cost_per_call}


def token(t) -> dict:
    """Jamais l'empreinte ni le jeton : seulement de quoi le reconnaitre."""
    return {"id": t.id, "nom": t.name, "prefixe": t.prefix, "scopes": list(t.scopes),
            "cree_le": t.created_at, "derniere_utilisation": t.last_used_at,
            "revoque_le": t.revoked_at}


def job(j) -> dict:
    return {"id": j.id, "type": j.kind, "statut": j.status, "resultat": j.result,
            "erreur": j.error, "cree_le": j.created_at,
            "commence_le": j.started_at, "termine_le": j.finished_at,
            "cle_idempotence": j.idempotency_key}


def manques(rapport: dict) -> list[dict]:
    """Ce qui empeche de valider les yeux fermes : echecs, non verifiables, jugements humains."""
    out: list[dict] = []
    for controle in rapport.get("controles", []):
        resultat = controle.get("resultat")
        if resultat == "echec":
            kind = "echec"
        elif resultat == "non_verifiable":
            kind = "a_juger" if controle.get("type") == "humain" else "non_verifiable"
        else:
            continue
        out.append({"critere": controle.get("critere"), "type": kind,
                    "observation": controle.get("observation")})
    return out


def resume_controles(rapport: dict) -> dict:
    controles = rapport.get("controles", [])
    return {
        "ok": sum(1 for c in controles if c.get("resultat") == "ok"),
        "echec": sum(1 for c in controles if c.get("resultat") == "echec"),
        "non_verifiable": sum(1 for c in controles if c.get("resultat") == "non_verifiable"),
        "a_juger": len([c for c in rapport.get("jugement_humain", [])]),
    }


def mission_state(store, m) -> dict:
    deliverable_row = store.latest_deliverable(m.id)
    evaluation_row = store.latest_evaluation_for_mission(m.id)
    data = mission(m)
    data["livrable"] = deliverable(deliverable_row, contenu=False) if deliverable_row else None
    data["evaluation"] = evaluation(evaluation_row, rapport=False) if evaluation_row else None
    return data


def task_state(store, t) -> dict:
    """Tache + sa derniere mission + son dernier livrable + sa derniere evaluation."""
    data = task(t)
    m = store.latest_mission_for_task(t.id)
    deliverable_row = store.latest_deliverable(m.id) if m else None
    evaluation_row = store.latest_evaluation_for_mission(m.id) if m else None
    data["mission"] = mission(m) if m else None
    data["livrable"] = deliverable(deliverable_row, contenu=False) if deliverable_row else None
    data["evaluation"] = evaluation(evaluation_row, rapport=False) if evaluation_row else None
    data["prerequis_manquants"] = [
        dep for dep in t.depends_on
        if (store.get_task(dep) is None or store.get_task(dep).status != TaskStatus.VALIDEE)
    ]
    data["peut_valider"] = _validable(t, deliverable_row, evaluation_row)
    return data


def _validable(task_row, deliverable_row, evaluation_row) -> bool:
    return (task_row.status == TaskStatus.A_VERIFIER and deliverable_row is not None
            and evaluation_row is not None and evaluation_row.status != ValidationStatus.ECHEC)


def inbox_item(store, project_row, task_row) -> dict:
    """Une entree de la file de validation : le livrable ET ce qui lui manque.

    La file est calculee a partir de la base : c'est la meme pour le telephone
    et pour la ligne de commande, il n'y a pas deux files.
    """
    m = store.latest_mission_for_task(task_row.id)
    deliverable_row = store.latest_deliverable(m.id) if m else None
    evaluation_row = store.latest_evaluation_for_mission(m.id) if m else None
    reason = None
    if deliverable_row is None:
        reason = "aucun livrable recu"
    elif evaluation_row is None:
        reason = "livrable pas encore controle"
    elif evaluation_row.status == ValidationStatus.ECHEC:
        reason = "evaluation en echec : prepare une correction avant de valider"
    item = {
        "projet": {"id": project_row.id, "nom": project_row.name},
        "tache": task(task_row),
        "mission": mission(m) if m else None,
        "livrable": deliverable(deliverable_row) if deliverable_row else None,
        "evaluation": evaluation(evaluation_row) if evaluation_row else None,
        "coherence": evaluation_row.report.get("coherence") if evaluation_row else None,
        "jugement_humain": evaluation_row.report.get("jugement_humain", []) if evaluation_row else [],
        "prete_a_valider": _validable(task_row, deliverable_row, evaluation_row),
        "raison_blocage": reason,
    }
    item["manques"] = item["evaluation"]["manques"] if item["evaluation"] else []
    item["resume_controles"] = (item["evaluation"]["resume_controles"] if item["evaluation"]
                                else {"ok": 0, "echec": 0, "non_verifiable": 0, "a_juger": 0})
    return item


# ---- modeles : ce que l'application affiche avant de choisir
def modele(store, model_id: str, fournisseur: str, defaut: bool = False, choisi: bool = False,
           source: str = "instantane") -> dict:
    """Un modele et ce qu'on sait de lui : prix par million, support des outils.

    `prix_connu` est faux quand aucun prix n'est disponible : l'application doit alors dire
    « cout inconnu », jamais afficher 0.
    """
    prices = model_catalog.prices_for(store, model_id)
    gratuit = model_catalog.is_free(store, model_id)
    return {"id": model_id, "fournisseur": fournisseur, "defaut": defaut, "choisi": choisi,
            "source": source,
            "prix_entree": prices[0] if prices else None,
            "prix_sortie": prices[1] if prices else None,
            "prix_connu": prices is not None,
            "gratuit": gratuit,
            "outils": model_catalog.tools_support(store, model_id)}


def effectif(store, project_id: int | None = None, task_id: int | None = None) -> dict:
    """Modele qui s'applique a ce projet ou cette tache, et d'ou vient le choix."""
    found = model_catalog.resolve_for(store, project_id, task_id)
    if found is None:
        fournisseur = os.environ.get("AI_COMMANDER_PROVIDER", "anthropic").strip().lower()
        connu = settings.prices_configured()
        return {"portee": "defaut", "id": None, "modele": settings.llm_model(),
                "fournisseur": fournisseur, "prix_entree": settings.price_in() if connu else None,
                "prix_sortie": settings.price_out() if connu else None,
                "prix_connu": connu, "outils": None}
    portee, provider, model_id = found
    return dict(modele(store, model_id, provider), portee=portee, modele=model_id)


def catalogue_modeles(store, project_id: int | None = None, task_id: int | None = None) -> dict:
    """Catalogue complet pour l'application : instantane, modeles enregistres, modele effectif.

    Le meme identifiant peut apparaitre chez deux fournisseurs de l'instantane : il n'est liste
    qu'une fois, avec le premier fournisseur qui le sert.
    """
    catalog = model_catalog.load_catalog()
    choisi = model_catalog.selected_model(store)
    vus: set[str] = set()
    modeles: list[dict] = []
    for name, provider in catalog.providers.items():
        for entry in provider.models:
            if entry.id in vus:
                continue
            vus.add(entry.id)
            modeles.append(modele(store, entry.id, name, defaut=entry.is_default,
                                  choisi=entry.id == choisi))
    enregistres = [modele(store, row["model_id"], row["provider"],
                          choisi=row["model_id"] == choisi, source="enregistre")
                   for row in model_catalog.registered(store)]
    return {"modeles": modeles, "enregistres": enregistres,
            "effectif": effectif(store, project_id, task_id),
            "instantane": {"date": catalog.snapshot_at, "source": catalog.source,
                           "licence": catalog.license}}
