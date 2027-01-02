"""Moteur de missions : brief, envoi autorise, collecte, corrections limitees."""
from ai_commander.core.commander import Commander
from ai_commander.core.errors import BudgetExceeded, MissionLimitError, PermissionDenied, ProducerError, StopActive
from ai_commander.core.models import Deliverable, Mission, MissionStatus, Project, Task, TaskStatus, ValidationStatus
from ai_commander.integrations.llm import is_billable
from ai_commander.intelligence.evaluation import correction_brief
from ai_commander.producers.adapters import LLMProducer
from ai_commander.producers.contracts import MissionRequest
from ai_commander.producers.registry import ProducerRegistry

DEFAULT_MAX_ATTEMPTS = 3


def send_action(producer_name: str) -> str:
    """Nom de l'autorisation exigee pour envoyer une mission a ce producteur."""
    return f"envoyer_mission:{producer_name}"


class MissionEngine:
    def __init__(self, commander: Commander, registry: ProducerRegistry, max_attempts: int = DEFAULT_MAX_ATTEMPTS):
        self.commander = commander
        self.registry = registry
        self.max_attempts = max_attempts

    @property
    def store(self):
        return self.commander.store

    def _brief(self, project: Project, task: Task) -> str:
        goals = "\n".join(f"- {o}" for o in self.store.list_objectives(project.id)) or "(aucun)"
        limits = "\n".join(f"- {c}" for c in self.store.list_constraints(project.id)) or "(aucune)"
        return (
            f"Projet : {project.name}\nDescription : {project.description or '(aucune)'}\n"
            f"Objectifs :\n{goals}\nContraintes :\n{limits}\n\n"
            f"Tache : {task.title}\nCriteres d'acceptation :\n{task.acceptance_criteria or '(aucun)'}"
        )

    def create_mission(self, task_id: int, producer_name: str) -> Mission:
        self.commander.ensure_running()
        task = self.store.get_task(task_id)
        if task is None:
            raise ValueError(f"Tache {task_id} introuvable")
        if task.status != TaskStatus.PRETE:
            raise ValueError(
                f"La tache #{task_id} doit etre « prete » (etat : {task.status.value}). "
                f"Utilise « commander task-status {task_id} prete »."
            )
        producer = self.registry.get_profile(producer_name)
        project = self.store.get_project(task.project_id)
        mission_id = self.store.create_mission(project.id, task.id, producer.id, self._brief(project, task))
        self.store.log_event(project.id, "mission_creee", f"#{mission_id} tache #{task.id} -> {producer.name}")
        return self.store.get_mission(mission_id)

    def run_mission(self, mission_id: int) -> Deliverable:
        """Envoie la mission au producteur et collecte le livrable (non verifie)."""
        self.commander.ensure_running()
        mission = self.store.get_mission(mission_id)
        if mission is None:
            raise ValueError(f"Mission {mission_id} introuvable")
        if mission.status not in (MissionStatus.PRETE, MissionStatus.ERREUR):
            raise ValueError(f"La mission #{mission_id} ne peut pas etre envoyee (etat : {mission.status.value})")
        producer = self.store.get_producer(mission.producer_id)
        self.commander.require_permission(mission.project_id, send_action(producer.name))
        adapter = self.registry.adapter_for(producer.name)
        if isinstance(adapter, LLMProducer) and is_billable(adapter.llm):
            # Aucune mission ne part sur un cout inconnu (prix non configures).
            self.commander.ensure_known_cost(mission.project_id, f"mission #{mission_id} -> {producer.name}")

        if mission.attempt >= self.max_attempts:
            self.store.update_mission(mission_id, status=MissionStatus.BLOQUEE)
            self.store.log_event(mission.project_id, "mission_bloquee", f"#{mission_id} : {self.max_attempts} tentatives atteintes")
            self.commander.memory.learn_from_mission(mission_id)
            raise MissionLimitError(f"Limite de {self.max_attempts} tentatives atteinte pour la mission #{mission_id}")

        project = self.store.get_project(mission.project_id)
        if project.budget is not None:
            spent = self.store.total_spent(project.id)
            if spent + producer.est_cost_per_call > project.budget:
                self.store.log_event(project.id, "budget_depasse", f"mission #{mission_id} : depense {spent}, budget {project.budget}")
                raise BudgetExceeded(
                    f"Budget insuffisant : depense {spent:.4f} + cout estime {producer.est_cost_per_call:.4f} > budget {project.budget:.4f}"
                )

        task = self.store.get_task(mission.task_id)
        attempt = mission.attempt + 1
        self.store.update_mission(mission_id, status=MissionStatus.ENVOYEE, attempt=attempt)
        self.store.log_event(project.id, "mission_envoyee", f"#{mission_id} tentative {attempt} -> {producer.name}")
        try:
            result = adapter.send(MissionRequest(
                mission.id, mission.brief, task.acceptance_criteria, should_stop=self.commander.is_stopped))
        except Exception as exc:  # frontiere avec un service externe : toute erreur est tracee
            self.store.update_mission(mission_id, status=MissionStatus.ERREUR)
            self.store.log_event(project.id, "mission_erreur", f"#{mission_id} : {exc}")
            raise ProducerError(f"Le producteur « {producer.name} » a echoue : {exc}") from exc

        estimated = result.cost <= 0 and producer.est_cost_per_call > 0
        cost = producer.est_cost_per_call if estimated else result.cost
        self.store.add_usage(project.id, producer.id, mission_id, cost, estimated, result.tokens_in,
                             result.tokens_out, tokens_estimated=result.tokens_estimated)
        deliverable_id = self.store.add_deliverable(mission_id, attempt, result.content, result.claimed_success)
        self.store.update_mission(mission_id, status=MissionStatus.RESULTAT_RECU)
        self.commander.set_task_status(task.id, TaskStatus.RESULTAT_RECU)
        self.store.log_event(project.id, "livrable_recu", f"mission #{mission_id} v{attempt} (non verifie)")
        return self.store.get_deliverable(deliverable_id)

    def prepare_correction(self, mission_id: int) -> Mission:
        """Prepare une nouvelle tentative a partir des ecarts observes (correction proportionnee)."""
        self.commander.ensure_running()
        mission = self.store.get_mission(mission_id)
        if mission is None:
            raise ValueError(f"Mission {mission_id} introuvable")
        evaluation = self.store.latest_evaluation_for_mission(mission_id)
        if evaluation is None or evaluation.status != ValidationStatus.ECHEC:
            raise ValueError("Aucune evaluation en echec : rien a corriger")
        if mission.attempt >= self.max_attempts:
            self.store.update_mission(mission_id, status=MissionStatus.BLOQUEE)
            self.store.log_event(mission.project_id, "mission_bloquee", f"#{mission_id} : limite de tentatives")
            self.commander.memory.learn_from_mission(mission_id)
            raise MissionLimitError(f"Limite de {self.max_attempts} tentatives atteinte pour la mission #{mission_id}")
        brief = (
            f"{mission.brief}\n\nCORRECTION (tentative {mission.attempt + 1}) :\n{correction_brief(evaluation)}"
        )
        self.store.update_mission(mission_id, status=MissionStatus.PRETE, brief=brief)
        self.commander.set_task_status(mission.task_id, TaskStatus.PRETE)
        self.store.log_event(mission.project_id, "correction_preparee", f"mission #{mission_id}")
        return self.store.get_mission(mission_id)

    def autopilot(self, task_id: int, producer_name: str, verifier) -> dict:
        """Mode autorise : envoie, verifie et corrige dans le perimetre autorise, puis S'ARRETE.

        Jamais de validation automatique : le resultat reste « a verifier » (decision de l'utilisateur).
        S'arrete et explique des qu'une autorisation, le budget ou la limite de tentatives manque.
        """
        self.commander.ensure_running()
        task = self.store.get_task(task_id)
        if task is None:
            raise ValueError(f"Tache {task_id} introuvable")
        if self.commander.get_mode(task.project_id) != "autorise":
            raise PermissionDenied(
                "Boucle automatique refusee : le projet est en mode « assiste ». "
                f"Passe en mode autorise avec « commander mode-set {task.project_id} autorise » "
                "et declare tes autorisations permanentes (« commander grant »)."
            )
        steps: list[str] = []
        mission = None
        if task.status == TaskStatus.PRETE:
            mission = self.create_mission(task_id, producer_name)
        elif task.status == TaskStatus.A_CORRIGER:
            mission = self.store.latest_mission_for_task(task_id)
            if mission is None:
                raise ValueError("Aucune mission a corriger pour cette tache")
            mission = self.prepare_correction(mission.id)
        else:
            raise ValueError(f"La tache #{task_id} doit etre « prete » ou « a_corriger » (etat : {task.status.value})")

        def stop(reason: str, evaluation: str | None = None) -> dict:
            self.store.log_event(task.project_id, "autopilot_arret", f"mission #{mission.id} : {reason}")
            return {"etat": "arret", "raison": reason, "mission_id": mission.id,
                    "tentatives": self.store.get_mission(mission.id).attempt, "evaluation": evaluation, "etapes": steps}

        evaluation = None
        for _ in range(self.max_attempts):
            try:
                deliverable = self.run_mission(mission.id)
                steps.append(f"livrable v{deliverable.version} recu (non verifie)")
                result = verifier.evaluate(mission.id)
                evaluation = result.status.value
                steps.append(f"evaluation : {evaluation}")
                if result.status != ValidationStatus.ECHEC:
                    self.store.log_event(task.project_id, "autopilot_fin", f"mission #{mission.id} : {evaluation}")
                    return {"etat": "pret_a_valider", "raison": "Controles termines : la validation finale est ta decision",
                            "mission_id": mission.id, "tentatives": deliverable.version,
                            "evaluation": evaluation, "etapes": steps}
                self.prepare_correction(mission.id)
                steps.append("correction preparee a partir des ecarts observes")
            except (PermissionDenied, BudgetExceeded, MissionLimitError, StopActive, ProducerError) as exc:
                return stop(str(exc), evaluation)
        return stop("Tentatives epuisees", evaluation)
