"""Facade du CORE : applique les regles (dependances, autorisations, budget, arret) et tient le journal."""
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from ai_commander import i18n
from ai_commander.config import settings
from ai_commander.core.errors import (  # noqa: F401  (re-exportes pour les autres modules et les tests)
    BudgetExceeded, CommanderError, CostUnknown, DependencyError, MissionLimitError, PermissionDenied,
    PlanError, ProducerError, SandboxError, StopActive,
)
from ai_commander.core.models import (
    AuthDecision, Authorization, MissionStatus, Project, StandingGrant, Task, TaskStatus, ValidationStatus,
)
from ai_commander.integrations import model_catalog
from ai_commander.memory.memory_service import MemoryService
from ai_commander.memory.project_store import ProjectStore

if TYPE_CHECKING:  # annotation seulement : l'import reel se fait dans `llm_for` (tests qui le remplacent)
    from ai_commander.integrations.llm import LLMClient

MODES = ("assiste", "autorise")
COST_ACTION = "cout_inconnu"
COST_APPROVAL_HOURS = settings.DEFAULT_COST_APPROVAL_HOURS  # defaut ; reglable par .env


def _approved_recently(decided_at: str | None, hours: float) -> bool:
    """Vrai si la decision date de moins de `hours` (une approbation perimee ne couvre rien)."""
    if not decided_at:
        return False
    try:
        decided = datetime.fromisoformat(decided_at)
    except ValueError:
        return False
    if decided.tzinfo is None:
        decided = decided.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - decided < timedelta(hours=hours)


def _hours_label(hours: float) -> str:
    """« 24 » plutot que « 24.0 » dans les messages, « 0.5 » reste « 0.5 »."""
    return str(int(hours)) if float(hours).is_integer() else f"{hours:g}"


def _expired(stamp: str | None) -> bool:
    """Vrai si l'horodatage est passe. Un horodatage illisible compte comme expire."""
    if not stamp:
        return False
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment <= datetime.now(timezone.utc)


class Commander:
    def __init__(self, store: ProjectStore):
        self.store = store
        self.memory = MemoryService(store)

    # ---- projets
    def create_project(self, name: str, description: str = "") -> Project:
        project_id = self.store.create_project(name, description)
        self.store.log_event(project_id, "projet_cree", name)
        return self._project(project_id)

    def _project(self, project_id: int) -> Project:
        project = self.store.get_project(project_id)
        if project is None:
            raise ValueError(i18n.t("err_projet_introuvable", id=project_id))
        return project

    def add_objective(self, project_id: int, text: str) -> None:
        self._project(project_id)
        self.store.add_objective(project_id, text)
        self.store.log_event(project_id, "objectif_ajoute", text)

    def add_constraint(self, project_id: int, text: str) -> None:
        self._project(project_id)
        self.store.add_constraint(project_id, text)
        self.store.log_event(project_id, "contrainte_ajoutee", text)

    def record_decision(self, project_id: int, text: str) -> None:
        """Trace une decision et sa justification (principe P10)."""
        self._project(project_id)
        self.store.log_event(project_id, "decision", text)
        self.memory.remember("projet", text, project_id, kind="decision", source="decision utilisateur",
                             reliability="verifie")

    # ---- budget
    def set_budget(self, project_id: int, amount: float | None) -> None:
        self._project(project_id)
        if amount is not None and amount < 0:
            raise ValueError("Le budget ne peut pas etre negatif")
        self.store.set_budget(project_id, amount)
        self.store.log_event(project_id, "budget_defini", "aucun" if amount is None else str(amount))

    def total_spent(self, project_id: int) -> float:
        return self.store.total_spent(project_id)

    def ensure_budget(self, project_id: int, cost: float, what: str = "action facturee") -> None:
        """Verifie le budget AVANT de depenser, pas apres.

        Appele avant tout ce qui coute : planification, discussion, envoi d'une
        mission. Le cout compare est une estimation (ou le cout declare du
        producteur) ; un budget non defini veut dire « aucune verification », pas
        « gratuit ».
        """
        project = self._project(project_id)
        if project.budget is None:
            return
        spent = self.store.total_spent(project_id)
        if spent + cost > project.budget:
            self.store.log_event(
                project_id, "budget_depasse",
                f"{what} : depense {spent:.4f} + cout estime {cost:.4f} > budget {project.budget:.4f}")
            raise BudgetExceeded(i18n.t(
                "err_budget", depense=f"{spent:.4f}",
                cout=f"{cost:.4f}", budget=f"{project.budget:.4f}"))

    # ---- arret d'urgence (spec 8.4)
    def set_stopped(self, stopped: bool) -> None:
        self.store.set_setting("emergency_stop", "1" if stopped else "0")
        self.store.log_event(None, "arret_urgence" if stopped else "reprise", "")

    def is_stopped(self) -> bool:
        return self.store.get_setting("emergency_stop", "0") == "1"

    def ensure_running(self) -> None:
        if self.is_stopped():
            raise StopActive(i18n.t("err_arret"))

    # ---- taches
    def add_task(self, project_id: int, title: str, criteria: str = "", depends_on: list[int] | None = None) -> Task:
        self._project(project_id)
        depends_on = list(depends_on or [])
        for dep in depends_on:
            dep_task = self.store.get_task(dep)
            if dep_task is None or dep_task.project_id != project_id:
                raise ValueError(f"Dependance invalide : la tache {dep} n'existe pas dans ce projet")
        task_id = self.store.add_task(project_id, title, criteria, depends_on)
        self.store.log_event(project_id, "tache_creee", f"#{task_id} {title}")
        return self._task(task_id)

    def _task(self, task_id: int) -> Task:
        task = self.store.get_task(task_id)
        if task is None:
            raise ValueError(i18n.t("err_tache_introuvable", id=task_id))
        return task

    def unmet_dependencies(self, task: Task) -> list[int]:
        return [d for d in task.depends_on if self._task(d).status != TaskStatus.VALIDEE]

    def set_task_status(self, task_id: int, new_status: TaskStatus) -> Task:
        task = self._task(task_id)
        if new_status == TaskStatus.PRETE:
            missing = self.unmet_dependencies(task)
            if missing:
                raise DependencyError(i18n.t("err_dependance", tache=task_id, manquants=missing))
        self.store.set_task_status(task_id, new_status)
        self.store.log_event(task.project_id, "tache_statut", f"#{task_id} {task.status.value} -> {new_status.value}")
        return self._task(task_id)

    def ready_tasks(self, project_id: int) -> list[Task]:
        """Taches a preparer dont tous les prerequis sont valides."""
        return [
            t for t in self.store.list_tasks(project_id)
            if t.status == TaskStatus.A_PREPARER and not self.unmet_dependencies(t)
        ]

    def validate_task(self, task_id: int, force: bool = False) -> Task:
        """Validation par l'utilisateur (decideur final, principe P1)."""
        task = self._task(task_id)
        if task.status != TaskStatus.A_VERIFIER and not force:
            raise ValueError(
                f"La tache #{task_id} doit etre « a_verifier » (etat : {task.status.value}). "
                "Utilise --force pour valider malgre tout."
            )
        mission = self.store.latest_mission_for_task(task_id)
        if mission is not None:
            self.store.update_mission(mission.id, status=MissionStatus.VALIDEE)
            deliverable = self.store.latest_deliverable(mission.id)
            if deliverable is not None:
                self.store.add_evaluation(
                    deliverable.id, ValidationStatus.VALIDE_UTILISATEUR,
                    {"synthese": "Valide par l'utilisateur" + (" (force)" if force else "")},
                )
        self.store.log_event(task.project_id, "validation_utilisateur", f"#{task_id} {task.title}")
        if mission is not None:
            self.memory.learn_from_mission(mission.id)
        return self.set_task_status(task_id, TaskStatus.VALIDEE)

    # ---- autorisations (refus par defaut)
    def request_authorization(self, project_id: int, action: str) -> Authorization:
        self._project(project_id)
        auth_id = self.store.add_authorization(project_id, action)
        self.store.log_event(project_id, "autorisation_demandee", action)
        return self.store.get_authorization(auth_id)

    def decide_authorization(self, auth_id: int, approve: bool) -> Authorization:
        auth = self.store.get_authorization(auth_id)
        if auth is None:
            raise ValueError(f"Autorisation {auth_id} introuvable")
        if auth.decision != AuthDecision.EN_ATTENTE:
            raise ValueError(f"Autorisation {auth_id} deja decidee ({auth.decision.value})")
        decision = AuthDecision.APPROUVEE if approve else AuthDecision.REFUSEE
        self.store.set_authorization_decision(auth_id, decision)
        self.store.log_event(auth.project_id, "autorisation_" + decision.value, auth.action)
        return self.store.get_authorization(auth_id)

    def revoke_authorization(self, auth_id: int) -> Authorization:
        """Retire une autorisation (accordee ou en attente). Rien n'est efface : c'est trace."""
        auth = self.store.get_authorization(auth_id)
        if auth is None:
            raise ValueError(f"Autorisation {auth_id} introuvable")
        if auth.revoked_at:
            raise ValueError(f"Autorisation {auth_id} deja revoquee")
        self.store.revoke_authorization(auth_id)
        self.store.log_event(auth.project_id, "autorisation_revoquee", auth.action)
        return self.store.get_authorization(auth_id)

    def describe_authorization(self, auth: Authorization) -> dict:
        """Etat lisible d'une autorisation : active, expiree, refusee, en attente, revoquee."""
        hours = settings.authorization_hours()
        expires_at = None
        if auth.decision == AuthDecision.APPROUVEE and auth.decided_at:
            try:
                moment = datetime.fromisoformat(auth.decided_at)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                expires_at = (moment + timedelta(hours=hours)).isoformat(timespec="seconds")
            except ValueError:
                expires_at = None
        if auth.revoked_at:
            etat = "revoquee"
        elif auth.decision == AuthDecision.EN_ATTENTE:
            etat = "en_attente"
        elif auth.decision == AuthDecision.REFUSEE:
            etat = "refusee"
        elif _approved_recently(auth.decided_at, hours):
            etat = "active"
        else:
            etat = "expiree"
        return {"id": auth.id, "action": auth.action, "decision": auth.decision.value,
                "etat": etat, "cree": auth.created_at, "decide": auth.decided_at,
                "expire": expires_at, "revoque": auth.revoked_at}

    def list_authorizations(self, project_id: int) -> list[dict]:
        """Autorisations d'un projet, avec leur etat reel (pas seulement la decision)."""
        return [self.describe_authorization(a)
                for a in self.store.list_authorizations(project_id)]

    # ---- modes d'autonomie (assiste par defaut) et autorisations permanentes
    def get_mode(self, project_id: int) -> str:
        return self.store.get_setting(f"mode:{project_id}", "assiste")

    def set_mode(self, project_id: int, mode: str) -> None:
        """Seul l'utilisateur change de mode (aucune autre voie dans le code)."""
        self._project(project_id)
        if mode not in MODES:
            raise ValueError(f"Mode inconnu : {mode} (disponibles : {', '.join(MODES)})")
        self.store.set_setting(f"mode:{project_id}", mode)
        self.store.log_event(project_id, "mode_modifie", mode)

    def add_grant(self, project_id: int, category: str, max_uses: int | None = None,
                  hours: float | None = None) -> StandingGrant:
        self._project(project_id)
        category = (category or "").strip()
        if not category or " " in category:
            raise ValueError("Categorie invalide (ex. envoyer_mission:redacteur, envoyer_mission:*, executer_commande)")
        if max_uses is not None and max_uses < 1:
            raise ValueError("max_uses doit etre >= 1")
        expires_at = None
        if hours is not None:
            if hours <= 0:
                raise ValueError("hours doit etre > 0")
            expires_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
        grant_id = self.store.add_grant(project_id, category, max_uses, expires_at)
        duree = f", {_hours_label(hours)} h" if hours is not None else ""
        self.store.log_event(project_id, "autorisation_permanente_creee",
                             f"{category} (max {max_uses if max_uses else 'illimite'}{duree})")
        return self.store.get_grant(grant_id)

    def revoke_grant(self, grant_id: int) -> None:
        grant = self.store.get_grant(grant_id)
        if grant is None:
            raise ValueError(f"Autorisation permanente {grant_id} introuvable")
        self.store.revoke_grant(grant_id)
        self.store.log_event(grant.project_id, "autorisation_permanente_revoquee", grant.category)

    def list_grants(self, project_id: int, active_only: bool = True) -> list[StandingGrant]:
        return self.store.list_grants(project_id, active_only)

    def describe_grant(self, grant: StandingGrant) -> dict:
        """Etat lisible d'une autorisation permanente : active, expiree, epuisee, revoquee."""
        if grant.revoked_at:
            etat = "revoquee"
        elif _expired(grant.expires_at):
            etat = "expiree"
        elif grant.max_uses is not None and grant.uses >= grant.max_uses:
            etat = "epuisee"
        else:
            etat = "active"
        return {"id": grant.id, "categorie": grant.category, "usages": grant.uses,
                "max": grant.max_uses, "cree": grant.created_at,
                "expire": grant.expires_at, "revoque": grant.revoked_at, "etat": etat}

    def _matching_grant(self, project_id: int, action: str) -> StandingGrant | None:
        for g in self.store.list_grants(project_id, active_only=True):
            if _expired(g.expires_at):
                continue
            matches = g.category == action or (g.category.endswith("*") and action.startswith(g.category[:-1]))
            if matches and (g.max_uses is None or g.uses < g.max_uses):
                return g
        return None

    def _explicit_decision(self, project_id: int, action: str) -> bool | None:
        """Derniere decision explicite encore valable pour cette action (None si aucune).

        Une approbation ne vaut plus autorisation permanente : elle couvre
        AI_COMMANDER_AUTH_APPROVAL_HOURS heures (24 par defaut), puis elle ne couvre
        plus rien et il faut la redonner. Un refus ne se perime pas. Une revocation
        retire la decision sans la transformer en refus : c'est le defaut qui s'applique.
        """
        hours = settings.authorization_hours()
        for auth in reversed(self.store.list_authorizations(project_id)):
            if auth.action != action or auth.decision == AuthDecision.EN_ATTENTE:
                continue
            if auth.revoked_at:
                return None
            if auth.decision == AuthDecision.REFUSEE:
                return False
            return True if _approved_recently(auth.decided_at, hours) else None
        return None

    def is_allowed(self, project_id: int, action: str) -> bool:
        """Une decision explicite l'emporte (y compris un refus). Sinon, en mode autorise seulement,
        une autorisation permanente active peut couvrir l'action. Refus par defaut."""
        explicit = self._explicit_decision(project_id, action)
        if explicit is not None:
            return explicit
        if self.get_mode(project_id) == "autorise":
            return self._matching_grant(project_id, action) is not None
        return False

    def require_permission(self, project_id: int, action: str) -> None:
        explicit = self._explicit_decision(project_id, action)
        if explicit is True:
            return
        if explicit is None and self.get_mode(project_id) == "autorise":
            grant = self._matching_grant(project_id, action)
            if grant is not None:
                self.store.use_grant(grant.id)
                self.store.log_event(project_id, "autorisation_permanente_utilisee",
                                     f"{action} (via {grant.category}, utilisation {grant.uses + 1})")
                return
        self.store.log_event(project_id, "action_refusee", action)
        raise PermissionDenied(i18n.t("err_permission", action=action, projet=project_id))

    # ---- modeles : le choix le plus precis gagne (tache, puis projet, puis choix global)
    def model_for(self, project_id: int | None = None,
                  task_id: int | None = None) -> tuple[str, str, str] | None:
        """(portee, fournisseur, identifiant) du modele qui s'applique, ou None.

        Aucun choix nulle part : le fournisseur de .env (Anthropic ou Gemini) reste la regle,
        exactement comme avant. Le choix ne route que les producteurs « llm » et les appels de
        planification et de discussion : il ne transforme pas les autres producteurs.
        """
        return model_catalog.resolve_for(self.store, project_id, task_id)

    def choose_model_for_project(self, project_id: int, model_id: str,
                                 require_tools: bool = False) -> tuple[str, str]:
        self._project(project_id)
        provider, entry = model_catalog.select_for_project(self.store, project_id, model_id,
                                                           require_tools=require_tools)
        self.store.log_event(project_id, "modele_projet", f"{entry.id} ({provider})")
        return provider, entry.id

    def clear_model_for_project(self, project_id: int) -> None:
        self._project(project_id)
        model_catalog.clear_for_project(self.store, project_id)
        self.store.log_event(project_id, "modele_projet_retire", "")

    def choose_model_for_task(self, task_id: int, model_id: str,
                              require_tools: bool = False) -> tuple[str, str]:
        task = self._task(task_id)
        provider, entry = model_catalog.select_for_task(self.store, task_id, model_id,
                                                        require_tools=require_tools)
        self.store.log_event(task.project_id, "modele_tache", f"#{task_id} {entry.id} ({provider})")
        return provider, entry.id

    def clear_model_for_task(self, task_id: int) -> None:
        task = self._task(task_id)
        model_catalog.clear_for_task(self.store, task_id)
        self.store.log_event(task.project_id, "modele_tache_retire", f"#{task_id}")

    def prices_for_model(self, model_id: str) -> tuple[float, float] | None:
        """Prix en cache pour ce modele, ou None : un appel route n'herite jamais des prix de .env."""
        return model_catalog.prices_for(self.store, model_id)

    def llm_for(self, project_id: int | None = None,
                task_id: int | None = None) -> tuple["LLMClient", str | None]:
        """Client reellement appele et identifiant du modele (None : fournisseur de .env).

        Un modele du catalogue part chez OpenRouter avec SON identifiant. Sans choix, le client
        de .env reprend la main : Anthropic et Gemini continuent de fonctionner comme avant.
        """
        from ai_commander.integrations.llm import OpenRouterClient, make_client

        found = self.model_for(project_id, task_id)
        if found is None:
            return make_client(), None
        _scope, provider, model_id = found
        model_catalog.ensure_callable(provider, model_id)
        return OpenRouterClient(model=model_id), model_id

    # ---- prix : la table du catalogue pour le modele choisi, sinon .env
    def current_prices(self) -> tuple[float, float]:
        """Prix utilises par le calcul de cout : (entree, sortie) par million de jetons.

        Le modele choisi dans le catalogue fixe la base : ses prix recuperes chez le
        fournisseur, caches en base. Sans prix pour ce modele, les prix de .env reprennent
        la main. Aucun prix n'est devine.
        """
        return model_catalog.effective_prices(self.store)

    def prices_known(self, model_id: str | None = None) -> bool:
        """Cout connu : pour un modele donne, ses prix en cache ; sans modele, la regle d'avant.

        Un modele du catalogue sans prix en cache n'emprunte pas ceux de .env : ils decrivent un
        autre fournisseur. Son cout est inconnu, et la regle du cout inconnu s'applique.
        """
        if model_id is not None:
            return model_catalog.prices_for(self.store, model_id) is not None
        return model_catalog.prices_known(self.store)

    def cost_decision(self, project_id: int) -> tuple[bool | None, int | None, bool]:
        """Derniere decision sur « cout inconnu » : (decision, id, expiree).

        Une approbation expire apres AI_COMMANDER_COST_APPROVAL_HOURS heures (24 par defaut) :
        il faut la redonner.
        Un refus, lui, ne se perime pas : il reste un non jusqu'a ce que l'utilisateur change d'avis.
        """
        hours = settings.cost_approval_hours()
        for auth in reversed(self.store.list_authorizations(project_id)):
            if auth.action != COST_ACTION or auth.decision == AuthDecision.EN_ATTENTE:
                continue
            if auth.revoked_at:
                return None, auth.id, False   # revoquee : plus aucune decision, rien d'expire
            if auth.decision == AuthDecision.REFUSEE:
                return False, auth.id, False
            if _approved_recently(auth.decided_at, hours):
                return True, auth.id, False
            return None, auth.id, True
        return None, None, False

    def ensure_known_cost(self, project_id: int, what: str = "action facturee",
                          model_id: str | None = None) -> None:
        """Prix non configures : un avertissement unique, puis blocage jusqu'a approbation explicite.

        Decision de l'utilisateur (2 janvier 2027) : aucune action facturee ne demarre sur un cout
        inconnu, l'avertissement ne se repete pas a chaque tache, et l'approbation est explicite.
        L'approbation se donne comme toute autorisation (« commander auth-decide <id> approve »)
        et expire au bout de AI_COMMANDER_COST_APPROVAL_HOURS heures (24 par defaut) :
        reapprouver la renouvelle.
        """
        if self.prices_known(model_id):
            return
        decision, auth_id, expired = self.cost_decision(project_id)
        if decision is True:
            return
        if decision is False:
            raise CostUnknown(i18n.t("err_cout_inconnu_refuse", projet=project_id))
        pending = [
            a for a in self.store.list_authorizations(project_id)
            if a.action == COST_ACTION and a.decision == AuthDecision.EN_ATTENTE and not a.revoked_at
        ]
        if pending:
            raise CostUnknown(i18n.t("err_cout_inconnu_bloque", id=pending[-1].id))
        auth = self.request_authorization(project_id, COST_ACTION)
        if expired:
            self.store.log_event(project_id, "cout_inconnu_expire",
                                 f"approbation #{auth_id} expiree, autorisation #{auth.id} demandee")
            raise CostUnknown(i18n.t("err_cout_inconnu_expire", id=auth.id,
                                     heures=_hours_label(settings.cost_approval_hours())))
        detail = what if model_id is None else f"{what} (modele {model_id}, prix non recupere)"
        self.store.log_event(project_id, "cout_inconnu_avertissement",
                             f"{detail} : prix non configures, autorisation #{auth.id} demandee")
        if model_id is not None:
            raise CostUnknown(i18n.t("err_cout_inconnu_modele", modele=model_id, quoi=what,
                                     id=auth.id, heures=_hours_label(settings.cost_approval_hours())))
        raise CostUnknown(i18n.t("err_cout_inconnu_avertissement", quoi=what, id=auth.id,
                                 heures=_hours_label(settings.cost_approval_hours())))

    # ---- vue d'ensemble
    def summary(self, project_id: int) -> dict:
        project = self._project(project_id)
        return {
            "projet": project,
            "objectifs": self.store.list_objectives(project_id),
            "contraintes": self.store.list_constraints(project_id),
            "taches": self.store.list_tasks(project_id),
            "autorisations": self.store.list_authorizations(project_id),
            "missions": self.store.list_missions(project_id),
            "budget": project.budget,
            "depense": self.store.total_spent(project_id),
        }
