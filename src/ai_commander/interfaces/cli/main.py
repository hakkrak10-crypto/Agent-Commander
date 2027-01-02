"""Interface terminal : commande `commander`."""
import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from ai_commander import i18n
from ai_commander.config import settings
from ai_commander.core.commander import Commander
from ai_commander.core.errors import CommanderError, KnowledgeError
from ai_commander.core.models import TaskStatus
from ai_commander.execution.command_gateway import CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.integrations import model_catalog
from ai_commander.integrations.llm import make_client
from ai_commander.integrations.web import WebGateway
from ai_commander.intelligence import planner, research
from ai_commander.intelligence.chat import ChatEngine, render_history, render_reply
from ai_commander.intelligence.context_engine import LABELS, ContextEngine, render_reading
from ai_commander.intelligence.reporting import build_bilan, render_bilan
from ai_commander.memory.memory_service import RELIABILITY, SCOPES
from ai_commander.intelligence.evaluation import VerificationEngine, render_evaluation
from ai_commander.intelligence.resource_intelligence import producer_report, render_report
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import KINDS, ProducerRegistry
from ai_commander.production import clip as clip_module
from ai_commander.production import runner as production
from ai_commander.production import thumbnail as thumbnail_module


@dataclass
class Context:
    store: ProjectStore
    commander: Commander
    registry: ProducerRegistry
    engine: MissionEngine
    verifier: VerificationEngine
    web: WebGateway


def build_context() -> Context:
    settings.load_dotenv()
    store = ProjectStore(settings.db_path())
    commander = Commander(store)
    registry = ProducerRegistry(store, llm_factory=make_client)
    gateway = CommandGateway(commander, Sandbox(settings.workspace_path()))
    web = WebGateway(commander)
    return Context(store, commander, registry, MissionEngine(commander, registry),
                   VerificationEngine(commander, gateway, web=web), web)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="commander", description="AI COMMANDER V0.2")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_text, *args):
        s = sub.add_parser(name, help=help_text)
        for a in args:
            s.add_argument(a[0], **a[1])
        return s

    ID = {"type": int}
    add("demo", "Demonstrateur complet sans cle API")
    add("project-create", "Creer un projet", ("name", {}), ("-d", {"dest": "description", "default": ""}))
    add("projects", "Lister les projets")
    add("objective-add", "Ajouter un objectif", ("project_id", ID), ("text", {}))
    add("constraint-add", "Ajouter une contrainte", ("project_id", ID), ("text", {}))
    add("budget-set", "Definir le budget du projet", ("project_id", ID), ("amount", {"type": float}))
    add("task-add", "Ajouter une tache", ("project_id", ID), ("title", {}),
        ("-c", {"dest": "criteria", "default": "", "help": "Criteres (separes par ;)"}),
        ("--depends", {"default": "", "help": "Ids prerequis, ex: 1,2"}))
    add("task-status", "Changer l'etat d'une tache", ("task_id", ID),
        ("status", {"choices": [t.value for t in TaskStatus]}))
    add("ready", "Taches pretes a demarrer", ("project_id", ID))
    add("validate", "Valider une tache verifiee (decision de l'utilisateur)", ("task_id", ID),
        ("--force", {"action": "store_true"}))
    add("plan", "Demander un plan au LLM (en attente de validation)", ("project_id", ID))
    add("plan-show", "Afficher le plan en attente", ("project_id", ID))
    add("plan-accept", "Accepter le plan et creer les taches", ("project_id", ID))
    add("plan-reject", "Refuser le plan en attente", ("project_id", ID))
    add("producer-add", "Declarer un producteur", ("name", {}),
        ("--kind", {"choices": list(KINDS), "default": "simulated"}),
        ("--capabilities", {"default": ""}), ("--cost", {"type": float, "default": 0.0, "help": "Cout estime par appel"}))
    add("producers", "Lister les producteurs")
    add("mission-create", "Creer une mission pour une tache prete", ("task_id", ID), ("producer", {}))
    add("mission-run", "Envoyer la mission au producteur", ("mission_id", ID))
    add("evaluate", "Verifier le dernier livrable", ("mission_id", ID))
    add("recherche-verifier", "Verifier un livrable de recherche : chaque citation est rechargee depuis sa source",
        ("livrable", {}), ("--projet", {"type": int, "required": True,
                                        "help": "projet qui porte la permission acceder_web"}))
    add("correct", "Preparer une correction apres un echec", ("mission_id", ID))
    add("deliverable", "Afficher le dernier livrable", ("mission_id", ID))
    add("missions", "Lister les missions", ("project_id", ID))
    add("cost", "Couts et consommation", ("project_id", ID))
    add("resources", "Comparer les producteurs", ("capability", {"nargs": "?", "default": None}))
    add("modeles", "Lister les fournisseurs et leurs modeles, marquer le defaut et le choix",
        ("--fournisseur", {"default": None, "help": "limiter a un fournisseur (ex. openrouter, nous)"}),
        ("--outils", {"action": "store_true",
                      "help": "ne garder que les modeles dont le support des outils est etabli"}))
    add("modele-choisir", "Choisir le modele global du catalogue (identifiant inconnu refuse)", ("modele", {}),
        ("--outils", {"action": "store_true", "help": "exiger le support des appels d'outils"}))
    add("modele-projet", "Choisir le modele d'un projet (les taches sans choix propre l'utilisent)",
        ("project_id", ID), ("modele", {"nargs": "?", "default": None}),
        ("--aucun", {"action": "store_true", "help": "retirer le choix du projet"}),
        ("--outils", {"action": "store_true", "help": "exiger le support des appels d'outils"}))
    add("modele-tache", "Choisir le modele d'une tache (il l'emporte sur le projet)",
        ("task_id", ID), ("modele", {"nargs": "?", "default": None}),
        ("--aucun", {"action": "store_true", "help": "retirer le choix de la tache"}),
        ("--outils", {"action": "store_true", "help": "exiger le support des appels d'outils"}))
    add("modele-effectif", "Modele qui s'applique a un projet ou a une tache, et d'ou il vient",
        ("--projet", {"type": int, "default": None}), ("--tache", {"type": int, "default": None}))
    add("modele-ajouter", "Enregistrer un modele a la main (hors instantane), avec ses prix et ses outils",
        ("modele", {}),
        ("--fournisseur", {"default": "openrouter", "help": "fournisseur du modele (openrouter par defaut)"}),
        ("--prix-entree", {"type": float, "default": None, "help": "prix d'entree par million de jetons"}),
        ("--prix-sortie", {"type": float, "default": None, "help": "prix de sortie par million de jetons"}),
        ("--outils", {"action": "store_true", "help": "le modele supporte les appels d'outils"}),
        ("--sans-outils", {"action": "store_true", "help": "le modele ne les supporte pas"}),
        ("--gratuit", {"action": "store_true",
                       "help": "le modele est gratuit (prix 0 connus, pas « non renseigne »)"}))
    add("modele-retirer", "Retirer un modele enregistre a la main", ("modele", {}))
    add("modeles-prix", "Prix en cache (par million de jetons) et leur date de recuperation",
        ("--modele", {"default": None, "help": "afficher un modele precis"}),
        ("--tous", {"action": "store_true", "help": "tous les modeles en cache"}))
    add("modeles-rafraichir", "Lire les prix chez OpenRouter et les mettre en cache (permission acceder_web)",
        ("project_id", ID))
    add("thumbnail", "Mission thumbnail : brief, producteur, attente, verdict", ("sujet", {}),
        ("--titre", {"default": None, "help": "titre EXACT a afficher (defaut : le sujet)"}),
        ("--format", {"choices": list(thumbnail_module.FORMATS), "default": "vertical"}),
        ("--logos", {"default": "PlaceGame", "help": "logos separes par des virgules"}),
        ("--producteur", {"default": None, "help": "imposer un producteur du registre"}),
        ("--attendre", {"type": float, "default": 600.0,
                        "help": "secondes d'attente du livrable (0 : deposer et rendre la main)"}),
        ("--mission", {"type": int, "default": None,
                       "help": "reprendre une mission deja deployee : verifier son livrable"}),
        ("--dossier", {"default": None,
                       "help": "racine des missions (defaut AI_COMMANDER_MUSE_WORK)"}))
    add("clip", "Mission clip : brief, producteur, attente, verdict", ("sujet", {}),
        ("--duree", {"type": float, "default": 10.0, "help": "duree cible en secondes"}),
        ("--format", {"choices": list(clip_module.FORMATS), "default": "vertical"}),
        ("--audio", {"action": "store_true", "help": "le brief attend une piste audio"}),
        ("--producteur", {"default": None, "help": "imposer un producteur du registre"}),
        ("--sans-muse", {"action": "store_true",
                         "help": "aller directement aux alternatives prouvees"}),
        ("--attendre", {"type": float, "default": 600.0,
                        "help": "secondes d'attente du livrable (0 : deposer et rendre la main)"}),
        ("--mission", {"type": int, "default": None,
                       "help": "reprendre une mission deja deployee : verifier son livrable"}),
        ("--dossier", {"default": None,
                       "help": "racine des missions (defaut AI_COMMANDER_MUSE_WORK)"}))
    add("auth-request", "Demander une autorisation", ("project_id", ID), ("action", {}))
    add("auth-decide", "Approuver ou refuser", ("auth_id", ID), ("decision", {"choices": ["approve", "deny"]}))
    add("auth-list", "Lister les autorisations et leur etat reel (active, expiree, refusee, revoquee)",
        ("project_id", ID))
    add("auth-revoke", "Retirer une autorisation (accordee ou en attente)", ("auth_id", ID))
    add("show", "Etat complet d'un projet", ("project_id", ID))
    add("log", "Journal d'un projet", ("project_id", ID))
    add("stop", "Arret d'urgence")
    add("resume", "Lever l'arret d'urgence")
    add("bilan", "Bilan honnete du projet", ("project_id", ID), ("--court", {"action": "store_true"}))
    add("mode-set", "Mode d'autonomie : assiste (defaut) ou autorise", ("project_id", ID),
        ("mode", {"choices": ["assiste", "autorise"]}))
    add("mode-show", "Afficher le mode d'autonomie", ("project_id", ID))
    add("grant", "Autorisation permanente par categorie (mode autorise)", ("project_id", ID), ("category", {}),
        ("--max-uses", {"type": int, "default": None}),
        ("--hours", {"type": float, "default": None,
                     "help": "duree de validite en heures (defaut : sans limite de temps)"}))
    add("grants", "Lister les autorisations permanentes", ("project_id", ID))
    add("grant-revoke", "Revoquer une autorisation permanente", ("grant_id", ID))
    add("autopilot", "Mode autorise : envoyer, verifier, corriger dans le perimetre (jamais de validation auto)",
        ("task_id", ID), ("producer", {}))
    add("memory-add", "Memoriser un element", ("scope", {"choices": list(SCOPES)}), ("content", {}),
        ("--project", {"type": int, "default": None}), ("--kind", {"default": "note"}),
        ("--topic", {"default": None}), ("--source", {"default": "utilisateur"}),
        ("--reliability", {"choices": ["verifie", "hypothese"], "default": "hypothese"}),
        ("--ttl-hours", {"type": float, "default": None}), ("--durable", {"action": "store_true"}))
    add("memory-list", "Lister la memoire", ("--scope", {"choices": list(SCOPES), "default": None}),
        ("--project", {"type": int, "default": None}), ("--all", {"action": "store_true", "help": "inclut expires/obsoletes/archives"}))
    add("memory-show", "Detail d'un element de memoire", ("item_id", ID))
    add("memory-recall", "Retrouver les elements utiles a un contexte", ("query", {"nargs": "?", "default": ""}),
        ("--project", {"type": int, "default": None}))
    add("memory-correct", "Corriger un element", ("item_id", ID), ("content", {}),
        ("--reliability", {"choices": list(RELIABILITY), "default": None}))
    add("memory-obsolete", "Marquer un element comme depasse", ("item_id", ID))
    add("memory-delete", "Supprimer un element", ("item_id", ID))
    add("memory-purge", "Supprimer/archiver les elements expires")
    add("memory-conflicts", "Informations contradictoires a arbitrer", ("--project", {"type": int, "default": None}))
    add("context", "Analyser un message (indices prudents, adaptation du ton seulement)", ("text", {}),
        ("--project", {"type": int, "default": None}), ("--no-save", {"action": "store_true"}))
    add("context-correct", "Corriger un indice contextuel memorise", ("item_id", ID),
        ("label", {"choices": ["neutre", *LABELS]}))
    add("chat", "Discuter avec l'outil dans n'importe quelle langue (sans message : conversation interactive)",
        ("project_id", ID), ("message", {"nargs": "?", "default": None}),
        ("--session", {"type": int, "default": None}),
        ("--new", {"action": "store_true", "help": "Demarrer une nouvelle conversation"}))
    add("chat-confirm", "Appliquer la proposition en attente", ("session_id", ID))
    add("chat-cancel", "Jeter la proposition en attente", ("session_id", ID))
    add("chat-show", "Historique d'une conversation", ("session_id", ID))
    add("chat-sessions", "Lister les conversations d'un projet", ("project_id", ID))
    return p


def show_project(ctx: Context, project_id: int) -> None:
    s = ctx.commander.summary(project_id)
    p = s["projet"]
    print(i18n.t("projet_titre", id=p.id, nom=p.name))
    if p.description:
        print(p.description)
    budget = i18n.t("budget_aucun") if s["budget"] is None else f"{s['budget']:.2f}"
    print(i18n.t("budget_ligne", budget=budget, depense=f"{s['depense']:.4f}"))
    print("\n" + i18n.t("label_objectifs"))
    for o in s["objectifs"] or [i18n.t("liste_vide")]:
        print(f"  - {o}")
    print(i18n.t("label_contraintes"))
    for c in s["contraintes"] or [i18n.t("liste_vide_f")]:
        print(f"  - {c}")
    print(i18n.t("label_taches"))
    for t in s["taches"] or []:
        deps = i18n.t("tache_apres", deps=t.depends_on) if t.depends_on else ""
        print(f"  #{t.id} [{t.status.value}] {t.title}{deps}")
    if not s["taches"]:
        print(i18n.t("aucune_tache"))
    print(i18n.t("label_missions"))
    for m in s["missions"] or []:
        print("  " + i18n.t("mission_ligne", id=m.id, tache=m.task_id,
                            statut=m.status.value, tentative=m.attempt))
    if not s["missions"]:
        print(i18n.t("aucune_mission"))
    print(i18n.t("label_autorisations"))
    for a in s["autorisations"] or []:
        # L'etat reel (active, expiree, refusee, revoquee) et non la decision brute :
        # une approbation expiree ou retiree ne doit pas s'afficher comme un accord.
        print(i18n.t("autorisation_ligne", id=a.id,
                     decision=ctx.commander.describe_authorization(a)["etat"], action=a.action))
    if not s["autorisations"]:
        print(i18n.t("aucune_autorisation"))


def render_production(r: dict) -> str:
    """Rendu d'une mission de production : producteur, dossier, verdict, suite.

    Sortie en francais, comme les modules production eux-memes : leurs briefs,
    leurs journaux et leurs raisons de refus sont des faits enregistres.
    """
    choix = r["producteur"]
    lignes = [f"Mission {r['type']} #{r['mission_id']} deployee dans {r['dossier']}",
              f"Producteur : {choix['producteur']} ({choix['mode']}) - {choix['raison']}"]
    if choix.get("condition"):
        lignes.append(f"Condition : {choix['condition']}")
    statut = r["statut"]
    if statut == "en_attente":
        lignes.append("Aucun livrable dans le delai : la mission reste en attente sur place.")
        lignes.append(f"Quand le livrable est depose avec DONE, reprends-la : "
                      f"--mission {r['mission_id']} --dossier {Path(r['dossier']).parent}")
    elif statut == "brief_pret":
        lignes.append(f"Producteur sans API ici : le brief est pret dans "
                      f"{r['dossier']}/MISSION.md")
        lignes.append("Traite-le a la main, depose le clip.mp4 puis DONE dans ce dossier, "
                      f"et reprends : --mission {r['mission_id']} --dossier "
                      f"{Path(r['dossier']).parent}")
    elif statut == "refus_producteur":
        resultat = r["resultat"]
        lignes.append("Le producteur a refuse la mission (ce n'est pas un echec de Commander) :")
        lignes.append(f"  {resultat['message_exact']}")
        lignes.append("Alternatives reelles, avec leurs conditions :")
        for a in resultat["alternatives"]:
            lignes.append(f"  - {a['producteur']} ({a['mode']}) : {a['note']} ; {a['condition']}")
    else:
        verdict = r.get("verdict") or {}
        lignes.append("Verdict : accepte" if statut == "accepte" else "Verdict : refuse")
        details = verdict.get("details") or {}
        for cle in ("dimensions", "taille_octets", "duree_s", "ecart_duree_s",
                    "format_image", "codec_video", "pistes_audio", "ocr_disponible"):
            if cle in details:
                lignes.append(f"  {cle} : {details[cle]}")
        if verdict.get("raisons"):
            lignes.append("Raisons :")
            lignes += [f"  - {raison}" for raison in verdict["raisons"]]
        if statut == "refuse":
            lignes.append(f"Demande de correction ecrite : {r['dossier']}/CORRECTION.md")
    return "\n".join(lignes)


RESEARCH_STATUS_KEYS = {
    "verifiee": "recherche_statut_verifiee",
    "introuvable": "recherche_statut_introuvable",
    "citation_trop_courte": "recherche_statut_citation_trop_courte",
    "texte_masque": "recherche_statut_texte_masque",
    "contenu_suspect": "recherche_statut_contenu_suspect",
    "source_inaccessible": "recherche_statut_source_inaccessible",
}


def research_status(statut: str) -> str:
    """Statut d'une affirmation -> libelle de la langue de l'interface."""
    return i18n.t(RESEARCH_STATUS_KEYS.get(statut, "recherche_statut_autre"))


def render_research(report: dict) -> str:
    """Rendu d'une verification de citations : le bilan, puis chaque source rechargee.

    Le bilan et les details viennent du module research (faits enregistres, en francais) ;
    seule la presentation est traduite, comme pour les autres sorties.
    """
    resultats = report["resultats"]
    details = ""
    for statut, n in report["par_statut"].items():
        if statut != "verifiee":
            details += i18n.t("recherche_detail_statut", n=n, statut=research_status(statut))
    lignes = [i18n.t("recherche_bilan", verifiees=report["par_statut"].get("verifiee", 0),
                     total=len(resultats), details=details)]
    for r in resultats:
        ligne = i18n.t("recherche_ligne", statut=research_status(r["statut"]), url=r["url"])
        if r.get("detail"):
            ligne += i18n.t("recherche_detail", detail=r["detail"])
        lignes.append(ligne)
    return "\n".join(lignes)


def cost_label(row: dict) -> str:
    """Cout affiche : un appel a cout inconnu ne doit jamais ressembler a un appel gratuit.

    Le cout inconnu est enregistre a 0 (convention du depot : 0 veut dire « non renseigne ») et
    marque comme tel. S'il ne reste que des appels inconnus, la ligne le dit au lieu d'afficher 0.
    """
    inconnus = row.get("couts_inconnus") or 0
    if inconnus and inconnus >= row["appels"]:
        return i18n.t("cout_inconnu")
    texte = f"{row['cout']:.4f}"
    if inconnus:
        texte += i18n.t("cout_inconnu_detail", n=inconnus)
    return texte


def price_line(row: dict) -> str:
    """Une ligne de prix : modele, entree / sortie par million, support des outils."""
    outils = i18n.t("modeles_marque_outils") if row["supports_tools"] else ""
    if row["free"]:
        return i18n.t("modeles_prix_gratuit_ligne", modele=row["model_id"], outils=outils)
    return i18n.t("modeles_prix_ligne", modele=row["model_id"], entree=f"{row['price_in']:g}",
                  sortie=f"{row['price_out']:g}", outils=outils)


PORTEE_KEYS = {
    "tache": "modele_portee_tache",
    "projet": "modele_portee_projet",
    "choix": "modele_portee_choix",
}
OUTILS_KEYS = {True: "modele_outils_oui", False: "modele_outils_non", None: "modele_outils_inconnu"}


def render_selection(ctx: Context, project_id: int | None = None,
                     task_id: int | None = None) -> list[str]:
    """Modele effectif, d'ou vient ce choix, ses prix et son support des outils.

    Un seul modele repond a la question « qui appelle-t-on ? » : le choix le plus precis gagne
    (tache, puis projet, puis choix global). Sans aucun choix, le fournisseur de .env reste la
    regle, exactement comme avant. Les prix affiches sont ceux du modele effectif : un modele
    sans prix en cache est annonce a cout inconnu, jamais a zero.
    """
    found = model_catalog.resolve_for(ctx.store, project_id, task_id)
    if found is None:
        return [i18n.t("modele_effectif_aucun", modele=settings.llm_model(),
                       fournisseur=os.environ.get("AI_COMMANDER_PROVIDER", "anthropic").strip().lower())]
    portee, provider, model_id = found
    lignes = [i18n.t("modele_effectif_titre", portee=i18n.t(PORTEE_KEYS.get(portee, portee)),
                     modele=model_id, fournisseur=provider)]
    prices = model_catalog.prices_for(ctx.store, model_id)
    row = ctx.store.get_model_price(model_id)
    declared = ctx.store.get_custom_model(model_id)
    if model_catalog.is_free(ctx.store, model_id):
        lignes.append(i18n.t("modele_prix_gratuit"))
    elif prices and declared is not None:
        lignes.append(i18n.t("modele_prix_enregistre", entree=f"{prices[0]:g}",
                             sortie=f"{prices[1]:g}", date=declared["created_at"][:10]))
    elif prices and row:
        lignes.append(i18n.t("modele_prix_catalogue", entree=f"{prices[0]:g}", sortie=f"{prices[1]:g}",
                             date=row["fetched_at"][:10]))
    else:
        lignes.append(i18n.t("modele_prix_aucun"))
    lignes.append(i18n.t(OUTILS_KEYS[model_catalog.tools_support(ctx.store, model_id)]))
    return lignes


def render_models(ctx: Context, fournisseur: str | None = None, outils: bool = False) -> str:
    """Liste du catalogue : fournisseurs, modeles, defaut, choix, prix deja en cache.

    `outils` ne garde que les modeles dont le support des appels d'outils est etabli par les prix
    en cache : c'est le filtre a utiliser avant de choisir un modele pour une tache qui en a besoin.
    """
    catalog = model_catalog.load_catalog()
    lignes = [i18n.t("modeles_instantane", date=catalog.snapshot_at),
              i18n.t("modeles_entete", fournisseurs=len(catalog.providers), modeles=len(catalog.ids()))]
    if outils:
        lignes.append(i18n.t("modeles_filtre_outils"))
    chosen = model_catalog.selected_model(ctx.store)
    for name, provider in catalog.providers.items():
        if fournisseur and name != fournisseur:
            continue
        entries = [e for e in provider.models
                   if not outils or model_catalog.tools_support(ctx.store, e.id) is True]
        if outils and not entries:
            continue
        lignes.append(i18n.t("modeles_fournisseur", nom=provider.display_name or name,
                             n=len(entries), defaut=provider.default or i18n.t("liste_vide")))
        for entry in entries:
            marques = i18n.t("modeles_marque_defaut") if entry.is_default else ""
            if entry.id == chosen:
                marques += i18n.t("modeles_marque_choisi")
            row = ctx.store.get_model_price(entry.id)
            if row and row["free"]:
                marques += i18n.t("modeles_marque_gratuit")
            elif row and row["price_in"] > 0 and row["price_out"] > 0:
                marques += i18n.t("modeles_marque_prix", entree=f"{row['price_in']:g}",
                                  sortie=f"{row['price_out']:g}", date=row["fetched_at"][:10])
            if row and row["supports_tools"]:
                marques += i18n.t("modeles_marque_outils")
            lignes.append(i18n.t("modeles_ligne", id=entry.id, marques=marques))
    enregistres = model_catalog.registered(ctx.store)
    if outils:
        enregistres = [r for r in enregistres
                       if model_catalog.tools_support(ctx.store, r["model_id"]) is True]
    if enregistres:
        lignes.append(i18n.t("modeles_enregistres_entete"))
        for ligne in enregistres:
            marques = i18n.t("modeles_marque_choisi") if ligne["model_id"] == chosen else ""
            if ligne["free"]:
                marques += i18n.t("modeles_marque_gratuit")
            elif ligne["price_in"] and ligne["price_out"]:
                marques += i18n.t("modeles_marque_prix", entree=f"{ligne['price_in']:g}",
                                  sortie=f"{ligne['price_out']:g}", date=ligne["created_at"][:10])
            if ligne["supports_tools"]:
                marques += i18n.t("modeles_marque_outils")
            lignes.append(i18n.t("modeles_ligne", id=ligne["model_id"], marques=marques))
    lignes += render_selection(ctx)
    return "\n".join(lignes)


def render_prices(ctx: Context, modele: str | None = None, tous: bool = False) -> str:
    """Prix en cache : le resume, puis le modele demande, choisi, ou tous."""
    rows = ctx.store.list_model_prices()
    if not rows:
        return i18n.t("modeles_prix_vide")
    lignes = [i18n.t("modeles_prix_resume", n=len(rows),
                     date=ctx.store.model_prices_fetched_at() or i18n.t("liste_vide"),
                     source=rows[0]["source"])]
    if modele:
        row = ctx.store.get_model_price(modele)
        lignes.append(price_line(row) if row else i18n.t("modeles_prix_absent", modele=modele))
    elif not tous:
        chosen = model_catalog.selected_model(ctx.store)
        if chosen:
            row = ctx.store.get_model_price(chosen)
            lignes.append(price_line(row) if row else i18n.t("modeles_prix_absent", modele=chosen))
        else:
            lignes.append(i18n.t("modeles_aucun_choisi"))
    if tous:
        lignes += [price_line(row) for row in rows]
    return "\n".join(lignes)


def chat_interactive(chat: ChatEngine, project_id: int, session_id: int | None,
                     new_session: bool) -> None:
    """Conversation interactive : chaque reponse peut proposer une action, rien ne part sans /confirm."""
    session = chat.open_session(project_id, session_id, new_session)
    print(i18n.t("chat_entete", id=session.id, projet=project_id))
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        line = line.strip()
        if not line:
            continue
        if line in ("/quit", "/quitter", "/exit"):
            break
        if line in ("/confirm", "/confirmer"):
            try:
                print(i18n.t("chat_applique", detail=chat.confirm(session.id)["detail"]))
            except (ValueError, CommanderError) as exc:
                print(i18n.t("erreur", message=exc), file=sys.stderr)
            continue
        if line in ("/cancel", "/annuler"):
            try:
                chat.cancel(session.id)
                print(i18n.t("chat_jetee"))
            except (ValueError, CommanderError) as exc:
                print(i18n.t("erreur", message=exc), file=sys.stderr)
            continue
        try:
            reply = chat.send(project_id, line, session_id=session.id)
            i18n.set_language(reply.language)
            print(render_reply(reply))
        except (ValueError, CommanderError) as exc:
            print(i18n.t("erreur", message=exc), file=sys.stderr)


def run(args: argparse.Namespace, ctx: Context) -> None:
    c, store = ctx.commander, ctx.store
    cmd = args.cmd
    if cmd == "project-create":
        p = c.create_project(args.name, args.description)
        print(i18n.t("projet_cree", id=p.id, nom=p.name))
    elif cmd == "projects":
        for p in store.list_projects():
            print(i18n.t("projet_ligne", id=p.id, nom=p.name, date=p.created_at))
    elif cmd == "objective-add":
        c.add_objective(args.project_id, args.text)
        print(i18n.t("objectif_ajoute"))
    elif cmd == "constraint-add":
        c.add_constraint(args.project_id, args.text)
        print(i18n.t("contrainte_ajoutee"))
    elif cmd == "budget-set":
        c.set_budget(args.project_id, args.amount)
        print(i18n.t("budget_defini", montant=args.amount))
    elif cmd == "task-add":
        deps = [int(x) for x in args.depends.split(",") if x.strip()]
        t = c.add_task(args.project_id, args.title, args.criteria, deps)
        print(i18n.t("tache_creee", id=t.id, prerequis=t.depends_on or i18n.t("aucun_prerequis")))
    elif cmd == "task-status":
        t = c.set_task_status(args.task_id, TaskStatus(args.status))
        print(i18n.t("tache_statut", id=t.id, statut=t.status.value))
    elif cmd == "ready":
        tasks = c.ready_tasks(args.project_id)
        print("\n".join(i18n.t("tache_ligne", id=t.id, titre=t.title) for t in tasks)
              or i18n.t("aucune_tache_prete"))
    elif cmd == "validate":
        t = c.validate_task(args.task_id, args.force)
        print(i18n.t("tache_validee", id=t.id))
    elif cmd == "plan":
        llm, modele = c.llm_for(args.project_id)
        plan = planner.propose_plan(llm, c, args.project_id, model_id=modele)
        print(planner.render_plan(plan))
        print("\n" + i18n.t("plan_en_attente", projet=args.project_id))
    elif cmd == "plan-show":
        print(planner.render_plan(planner.load_pending_plan(c, args.project_id)))
    elif cmd == "plan-accept":
        tasks = planner.accept_plan(c, args.project_id)
        print(i18n.t("taches_creees", n=len(tasks)))
    elif cmd == "plan-reject":
        planner.reject_plan(c, args.project_id)
        print(i18n.t("plan_refuse"))
    elif cmd == "producer-add":
        caps = [x.strip() for x in args.capabilities.split(",") if x.strip()]
        pr = ctx.registry.register(args.name, args.kind, caps, args.cost)
        print(i18n.t("producteur_declare", id=pr.id, nom=pr.name, type=pr.kind))
        print(i18n.t("autorisation_a_demander", action=send_action(pr.name)))
    elif cmd == "producers":
        for pr in ctx.registry.list():
            print(i18n.t("producteur_ligne", id=pr.id, nom=pr.name, type=pr.kind,
                         capacites=", ".join(pr.capabilities) or i18n.t("producteur_aucune_capacite"),
                         cout=pr.est_cost_per_call))
    elif cmd == "mission-create":
        m = ctx.engine.create_mission(args.task_id, args.producer)
        print(i18n.t("mission_creee", id=m.id, statut=m.status.value))
    elif cmd == "mission-run":
        d = ctx.engine.run_mission(args.mission_id)
        print(i18n.t("livrable_recu", version=d.version, mission=args.mission_id))
    elif cmd == "evaluate":
        print(render_evaluation(ctx.verifier.evaluate(args.mission_id)))
    elif cmd == "recherche-verifier":
        try:
            with open(args.livrable, encoding="utf-8") as handle:
                content = handle.read()
        except OSError as exc:
            raise KnowledgeError(f"Livrable illisible : {args.livrable} ({exc.strerror})") from exc
        print(render_research(research.verify_claims(content, ctx.web, args.projet)))
    elif cmd == "correct":
        m = ctx.engine.prepare_correction(args.mission_id)
        print(i18n.t("correction_preparee", tentative=m.attempt + 1, mission=m.id))
    elif cmd == "deliverable":
        d = store.latest_deliverable(args.mission_id)
        if d is None:
            raise ValueError(i18n.t("err_livrable_absent"))
        print(i18n.t("livrable_titre", version=d.version) + "\n" + d.content)
    elif cmd == "missions":
        for m in store.list_missions(args.project_id):
            print(i18n.t("mission_ligne", id=m.id, tache=m.task_id, statut=m.status.value,
                         tentative=m.attempt))
    elif cmd == "cost":
        s = c.summary(args.project_id)
        budget = i18n.t("budget_aucun") if s["budget"] is None else f"{s['budget']:.4f}"
        print(i18n.t("budget_ligne", budget=budget, depense=f"{s['depense']:.4f}"))
        for u in store.usage_by_producer(args.project_id):
            print(i18n.t("cout_ligne", producteur=u["producteur"], appels=u["appels"],
                         cout=cost_label(u), estimes=u["estimes"],
                         entree=u["tokens_in"], sortie=u["tokens_out"])
                  + (i18n.t("cout_tokens_estimes", n=u["tokens_estimes"]) if u["tokens_estimes"] else ""))
        par_mission = store.usage_by_mission(args.project_id)
        if par_mission:
            print("Cout par mission :")
            for u in par_mission:
                if u["mission_id"] is None:
                    libelle = "  hors mission (planification, discussion)"
                else:
                    libelle = (f"  mission #{u['mission_id']} "
                               f"(tache #{u['tache_id']}, {u['producteur']})")
                estimes = f", {u['estimes']} estime(s)" if u["estimes"] else ""
                print(f"{libelle} : {cost_label(u)} ({u['appels']} appel(s){estimes})")
    elif cmd == "resources":
        print(render_report(producer_report(store, args.capability)))
    elif cmd == "modeles":
        print(render_models(ctx, args.fournisseur, args.outils))
    elif cmd == "modele-choisir":
        fournisseur, entry = model_catalog.select(store, args.modele, require_tools=args.outils)
        print(i18n.t("modele_choisi_ok", modele=entry.id, fournisseur=fournisseur))
        print(i18n.t("modeles_routage"))
    elif cmd == "modele-projet":
        if args.aucun:
            c.clear_model_for_project(args.project_id)
            print(i18n.t("modele_retire_projet", projet=args.project_id))
        elif args.modele:
            fournisseur, modele = c.choose_model_for_project(args.project_id, args.modele, args.outils)
            print(i18n.t("modele_projet_ok", projet=args.project_id, modele=modele,
                         fournisseur=fournisseur))
        else:
            raise ValueError(i18n.t("err_modele_manquant"))
    elif cmd == "modele-tache":
        if args.aucun:
            c.clear_model_for_task(args.task_id)
            print(i18n.t("modele_retire_tache", tache=args.task_id))
        elif args.modele:
            fournisseur, modele = c.choose_model_for_task(args.task_id, args.modele, args.outils)
            print(i18n.t("modele_tache_ok", tache=args.task_id, modele=modele, fournisseur=fournisseur))
        else:
            raise ValueError(i18n.t("err_modele_manquant"))
    elif cmd == "modele-ajouter":
        if args.outils and args.sans_outils:
            raise ValueError(i18n.t("err_outils_contradictoires"))
        outils = True if args.outils else (False if args.sans_outils else None)
        ligne = model_catalog.register(store, args.modele, args.fournisseur,
                                       args.prix_entree, args.prix_sortie, outils,
                                       free=args.gratuit)
        print(i18n.t("modele_ajoute", modele=ligne["model_id"], fournisseur=ligne["provider"]))
        if ligne["price_in"] is None:
            print(i18n.t("modele_prix_aucun"))
        print(i18n.t("modeles_routage"))
    elif cmd == "modele-retirer":
        if model_catalog.unregister(store, args.modele):
            print(i18n.t("modele_retire", modele=args.modele))
        else:
            raise ValueError(i18n.t("err_modele_absent", modele=args.modele))
    elif cmd == "modele-effectif":
        if args.projet is None and args.tache is None:
            raise ValueError(i18n.t("err_modele_cible"))
        projet = args.projet
        if args.tache is not None:
            tache = store.get_task(args.tache)
            if tache is None:
                raise ValueError(i18n.t("err_tache_introuvable", id=args.tache))
            projet = tache.project_id
        print("\n".join(render_selection(ctx, projet, args.tache)))
    elif cmd == "modeles-prix":
        print(render_prices(ctx, args.modele, args.tous))
    elif cmd == "modeles-rafraichir":
        r = model_catalog.refresh_prices(store, ctx.web, args.project_id)
        print(i18n.t("modeles_rafraichis", priced=r["priced"], sans_prix=r["sans_prix"],
                     gratuits=r["gratuits"], hors=r["hors_instantane"], date=r["date"]))
    elif cmd == "thumbnail":
        ctx.commander.ensure_running()
        brief = thumbnail_module.ThumbnailBrief(
            sujet=args.sujet, titre=args.titre or args.sujet, format=args.format,
            logos=[x.strip() for x in args.logos.split(",") if x.strip()])
        print(render_production(production.executer_thumbnail(
            brief, work_root=args.dossier, producteur=args.producteur,
            attendre_s=args.attendre, should_stop=ctx.commander.is_stopped,
            mission_id=args.mission)))
    elif cmd == "clip":
        ctx.commander.ensure_running()
        brief = clip_module.ClipBrief(
            sujet=args.sujet, duree_cible_s=args.duree, format=args.format,
            audio_attendu=args.audio)
        print(render_production(production.executer_clip(
            brief, work_root=args.dossier, producteur=args.producteur,
            attendre_s=args.attendre, should_stop=ctx.commander.is_stopped,
            tenter_muse=not args.sans_muse, mission_id=args.mission)))
    elif cmd == "auth-request":
        a = c.request_authorization(args.project_id, args.action)
        print(i18n.t("autorisation_demandee", id=a.id, action=a.action))
    elif cmd == "auth-decide":
        a = c.decide_authorization(args.auth_id, args.decision == "approve")
        print(i18n.t("autorisation_decision", id=a.id, decision=a.decision.value))
        etat = c.describe_authorization(a)
        if etat["expire"]:
            print(f"Valable jusqu'au {etat['expire']} "
                  f"(AI_COMMANDER_AUTH_APPROVAL_HOURS, {settings.authorization_hours():g} h).")
    elif cmd == "auth-list":
        lignes = c.list_authorizations(args.project_id)
        if not lignes:
            print("Aucune autorisation pour ce projet.")
        for a in lignes:
            details = f", expire le {a['expire']}" if a["expire"] else ""
            if a["revoque"]:
                details = f" (le {a['revoque']})"
            print(f"  #{a['id']} {a['action']} : {a['etat']}{details}")
    elif cmd == "auth-revoke":
        a = c.revoke_authorization(args.auth_id)
        print(f"Autorisation #{a.id} retiree ({a.action}) : elle ne couvre plus rien.")
    elif cmd == "show":
        show_project(ctx, args.project_id)
    elif cmd == "log":
        for e in store.list_events(args.project_id):
            print(f"{e['created_at']}  {e['kind']}  {e['detail']}")
    elif cmd == "bilan":
        print(render_bilan(build_bilan(c, args.project_id), short=args.court))
    elif cmd == "mode-set":
        c.set_mode(args.project_id, args.mode)
        print(i18n.t("mode_defini", projet=args.project_id, mode=args.mode))
        if args.mode == "autorise":
            print(i18n.t("rappel_autopilot"))
    elif cmd == "mode-show":
        print(c.get_mode(args.project_id))
    elif cmd == "grant":
        g = c.add_grant(args.project_id, args.category, args.max_uses, args.hours)
        print(i18n.t("grant_cree", id=g.id, categorie=g.category,
                     max=g.max_uses or i18n.t("grant_illimite"),
                     mode=c.get_mode(args.project_id)))
        if g.expires_at:
            print(f"Valable jusqu'au {g.expires_at}.")
    elif cmd == "grants":
        for g in c.list_grants(args.project_id) or []:
            print(i18n.t("grant_ligne", id=g.id, categorie=g.category, uses=g.uses,
                         max=g.max_uses or i18n.t("grant_illimite"))
                  + f" [{c.describe_grant(g)['etat']}]")
        if not c.list_grants(args.project_id):
            print(i18n.t("aucune_grant"))
    elif cmd == "grant-revoke":
        c.revoke_grant(args.grant_id)
        print(i18n.t("grant_revoque"))
    elif cmd == "autopilot":
        r = ctx.engine.autopilot(args.task_id, args.producer, ctx.verifier)
        print(i18n.t("autopilot_resultat", etat=r["etat"], raison=r["raison"]))
        for step in r["etapes"]:
            print(i18n.t("autopilot_etape", etape=step))
        if r["etat"] == "pret_a_valider":
            print(i18n.t("autopilot_a_toi", mission=r["mission_id"], tache=args.task_id))
    elif cmd == "memory-add":
        item, created = c.memory.remember(args.scope, args.content, args.project, kind=args.kind, topic=args.topic,
                                          source=args.source, reliability=args.reliability,
                                          ttl_hours=args.ttl_hours, durable=args.durable)
        expiration = i18n.t("memoire_expire", date=item.expires_at) if item.expires_at else ""
        print(i18n.t("memoire_creee" if created else "memoire_maj", id=item.id, scope=item.scope,
                     fiabilite=item.reliability, expiration=expiration))
    elif cmd == "memory-list":
        items = c.memory.list_items(args.scope, args.project, include_inactive=args.all)
        for i in items:
            expiration = i18n.t("memoire_ligne_expire", date=i.expires_at) if i.expires_at else ""
            print(i18n.t("memoire_ligne", id=i.id, scope=i.scope, fiabilite=i.reliability,
                         contenu=i.content[:90], expiration=expiration))
        if not items:
            print(i18n.t("memoire_vide"))
    elif cmd == "memory-show":
        i = c.memory.get(args.item_id)
        print(i18n.t("memoire_detail", id=i.id, scope=i.scope, projet=i.project_id, sujet=i.topic,
                     genre=i.kind, provenance=i.source, fiabilite=i.reliability, cree=i.created_at,
                     maj=i.updated_at, expire=i.expires_at or i18n.t("memoire_jamais"),
                     archive=i.archived, remplace=i.supersedes, contenu=i.content))
    elif cmd == "memory-recall":
        found = c.memory.recall(args.query, args.project, require_match=bool(args.query))
        for i, score in found:
            print(i18n.t("memoire_recall_ligne", id=i.id, score=score, scope=i.scope,
                         fiabilite=i.reliability, contenu=i.content[:100]))
        if not found:
            print(i18n.t("rien_de_pertinent"))
    elif cmd == "memory-correct":
        i = c.memory.correct(args.item_id, args.content, args.reliability)
        print(i18n.t("memoire_corrigee", id=i.id))
    elif cmd == "memory-obsolete":
        c.memory.mark_obsolete(args.item_id)
        print(i18n.t("memoire_obsolete"))
    elif cmd == "memory-delete":
        c.memory.delete(args.item_id)
        print(i18n.t("memoire_supprimee"))
    elif cmd == "memory-purge":
        r = c.memory.purge_expired()
        print(i18n.t("memoire_purge", supprimes=r["supprimes"], archives=r["archives"]))
    elif cmd == "memory-conflicts":
        groups = c.memory.conflicts(args.project)
        for g in groups:
            print(i18n.t("conflit", sujet=g[0].topic,
                         items=" | ".join(f"#{i.id} [{i.reliability}] {i.content[:60]}" for i in g)))
        if not groups:
            print(i18n.t("aucun_conflit"))
    elif cmd == "context":
        engine = ContextEngine(c.memory)
        reading = engine.analyze(args.text, args.project, persist=not args.no_save)
        print(render_reading(reading))
    elif cmd == "context-correct":
        ContextEngine(c.memory).correct(args.item_id, args.label)
        print(i18n.t("context_corrige"))
    elif cmd == "chat":
        chat = ChatEngine(c, ctx.engine)
        if args.message is not None:
            reply = chat.send(args.project_id, args.message,
                              session_id=args.session, new_session=args.new)
            i18n.set_language(reply.language)
            print(render_reply(reply))
        else:
            chat_interactive(chat, args.project_id, args.session, args.new)
    elif cmd == "chat-confirm":
        print(i18n.t("chat_applique", detail=ChatEngine(c, ctx.engine).confirm(args.session_id)["detail"]))
    elif cmd == "chat-cancel":
        ChatEngine(c, ctx.engine).cancel(args.session_id)
        print(i18n.t("chat_jetee"))
    elif cmd == "chat-show":
        messages = store.list_chat_messages(args.session_id)
        print(render_history(messages) or i18n.t("chat_vide"))
        pending = ChatEngine(c, ctx.engine).pending_action(args.session_id)
        if pending is not None:
            print(i18n.t("chat_attente", resume=pending.summary or pending.type,
                         id=args.session_id))
    elif cmd == "chat-sessions":
        sessions = store.list_chat_sessions(args.project_id)
        for sess in sessions:
            print(i18n.t("chat_session_ligne", id=sess.id,
                         langue=sess.language or i18n.t("langue_inconnue"),
                         cree=sess.created_at, maj=sess.updated_at))
        if not sessions:
            print(i18n.t("chat_aucune_session"))
    elif cmd == "stop":
        c.set_stopped(True)
        print(i18n.t("arret_actif"))
    elif cmd == "resume":
        c.set_stopped(False)
        print(i18n.t("reprise"))


def project_of(store: ProjectStore, args: argparse.Namespace) -> int | None:
    """Projet vise par la commande, quel que soit l'objet qu'elle nomme."""
    if getattr(args, "project_id", None) is not None:
        return args.project_id
    lookups = (
        ("task_id", store.get_task), ("mission_id", store.get_mission),
        ("auth_id", store.get_authorization), ("grant_id", store.get_grant),
        ("item_id", store.get_memory_item),
    )
    for name, getter in lookups:
        value = getattr(args, name, None)
        if value is None:
            continue
        found = getter(value)
        if found is not None:
            return found.project_id
    return None


def language_for(store: ProjectStore, args: argparse.Namespace) -> str:
    """Langue de l'interface : celle de la conversation en cours, francais par defaut."""
    session_id = getattr(args, "session_id", None) or getattr(args, "session", None)
    return i18n.resolve_language(store, project_id=project_of(store, args), session_id=session_id)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "demo":
        from ai_commander.interfaces.cli.demo import run_demo
        run_demo().store.close()
        return 0
    ctx = build_context()
    i18n.set_language(language_for(ctx.store, args))
    try:
        run(args, ctx)
        return 0
    except (ValueError, CommanderError) as exc:
        print(i18n.t("erreur", message=exc), file=sys.stderr)
        return 1
    finally:
        ctx.store.close()


if __name__ == "__main__":
    sys.exit(main())
