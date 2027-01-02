"""Moteur de missions : brief, envoi autorise, collecte, corrections limitees."""
from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.criteria import parse_criteria
from ai_commander.core.errors import BudgetExceeded, MissionLimitError, PermissionDenied, ProducerError, StopActive
from ai_commander.core.models import Deliverable, Mission, MissionStatus, Project, Task, TaskStatus, ValidationStatus
from ai_commander.integrations import model_catalog
from ai_commander.integrations.llm import estimate_call_cost, is_billable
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

    def _model_for(self, task: Task) -> str | None:
        """Modele qui s'applique a cette tache, ou None (fournisseur de .env, comme avant).

        Trois verifications avant de partir, chacune avec sa raison :
        - le fournisseur du modele a un client ici (sinon refus, aucun appel invente) ;
        - si la tache declare le critere « outils », le modele doit etre connu comme capable
          d'appels d'outils : un modele sans outils echouerait en route, pas au depart ;
        - les prix, eux, sont verifies juste apres par la regle du cout inconnu.
        """
        found = self.commander.model_for(task.project_id, task.id)
        if found is None:
            return None
        _portee, provider, model_id = found
        model_catalog.ensure_callable(provider, model_id)
        if any(c.kind == "outils" for c in parse_criteria(task.acceptance_criteria)):
            model_catalog.ensure_tools_supported(self.store, model_id)
        return model_id

    def create_mission(self, task_id: int, producer_name: str) -> Mission:
        self.commander.ensure_running()
        task = self.store.get_task(task_id)
        if task is None:
            raise ValueError(i18n.t("err_tache_introuvable", id=task_id))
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
            raise ValueError(i18n.t("err_mission_introuvable", id=mission_id))
        if mission.status not in (MissionStatus.PRETE, MissionStatus.ERREUR):
            raise ValueError(f"La mission #{mission_id} ne peut pas etre envoyee (etat : {mission.status.value})")
        producer = self.store.get_producer(mission.producer_id)
        self.commander.require_permission(mission.project_id, send_action(producer.name))
        task = self.store.get_task(mission.task_id)
        if task is None:
            raise ValueError(i18n.t("err_tache_introuvable", id=mission.task_id))
        # Le modele se resout au lancement, pas a la creation : le choix le plus recent gagne.
        model_id = self._model_for(task) if producer.kind == "llm" else None
        adapter = self.registry.adapter_for(producer.name, model_id)
        if isinstance(adapter, LLMProducer) and is_billable(adapter.llm):
            # Aucune mission ne part sur un cout inconnu : ni prix dans .env, ni prix en cache
            # pour ce modele. Un modele sans prix n'emprunte pas ceux d'un autre fournisseur.
            self.commander.ensure_known_cost(mission.project_id,
                                             f"mission #{mission_id} -> {producer.name}",
                                             model_id=model_id)

        if mission.attempt >= self.max_attempts:
            self.store.update_mission(mission_id, status=MissionStatus.BLOQUEE)
            self.store.log_event(mission.project_id, "mission_bloquee", f"#{mission_id} : {self.max_attempts} tentatives atteintes")
            self.commander.memory.learn_from_mission(mission_id)
            raise MissionLimitError(i18n.t("err_tentatives", max=self.max_attempts, mission=mission_id))

        project = self.store.get_project(mission.project_id)
        # Budget verifie AVANT l'appel, sur une borne haute pour un modele reel : entree estimee
        # au nombre de mots du brief et des criteres, sortie au plafond demande. Le cout inconnu,
        # lui, a deja ete traite juste au-dessus par `ensure_known_cost`.
        cout_estime = producer.est_cost_per_call
        if isinstance(adapter, LLMProducer) and is_billable(adapter.llm):
            prices = adapter.prices() if adapter.prices is not None else self.commander.current_prices()
            cout_estime = max(cout_estime, estimate_call_cost(
                f"{mission.brief}\n{task.acceptance_criteria}", LLMProducer.MAX_TOKENS, prices))
        self.commander.ensure_budget(mission.project_id, cout_estime,
                                     f"mission #{mission_id} -> {producer.name}")

        attempt = mission.attempt + 1
        self.store.update_mission(mission_id, status=MissionStatus.ENVOYEE, attempt=attempt)
        modele = f" (modele {model_id})" if model_id else ""
        self.store.log_event(project.id, "mission_envoyee",
                             f"#{mission_id} tentative {attempt} -> {producer.name}{modele}")
        try:
            result = adapter.send(MissionRequest(
                mission.id, mission.brief, task.acceptance_criteria, should_stop=self.commander.is_stopped))
        except Exception as exc:  # frontiere avec un service externe : toute erreur est tracee
            self.store.update_mission(mission_id, status=MissionStatus.ERREUR)
            self.store.log_event(project.id, "mission_erreur", f"#{mission_id} : {exc}")
            raise ProducerError(f"Le producteur « {producer.name} » a echoue : {exc}") from exc

        estimated = result.cost <= 0 and producer.est_cost_per_call > 0
        cost = producer.est_cost_per_call if estimated else result.cost
        # Modele route sans prix en cache : le cout n'est pas 0, il est inconnu. Il est marque
        # comme tel, pour qu'aucun total ne le fasse passer pour un appel gratuit.
        inconnu = model_id is not None and self.commander.prices_for_model(model_id) is None
        self.store.add_usage(project.id, producer.id, mission_id, cost, estimated, result.tokens_in,
                             result.tokens_out, tokens_estimated=result.tokens_estimated,
                             cost_unknown=inconnu)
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
            raise ValueError(i18n.t("err_mission_introuvable", id=mission_id))
        evaluation = self.store.latest_evaluation_for_mission(mission_id)
        if evaluation is None or evaluation.status != ValidationStatus.ECHEC:
            raise ValueError(i18n.t("err_aucune_evaluation"))
        if mission.attempt >= self.max_attempts:
            self.store.update_mission(mission_id, status=MissionStatus.BLOQUEE)
            self.store.log_event(mission.project_id, "mission_bloquee", f"#{mission_id} : limite de tentatives")
            self.commander.memory.learn_from_mission(mission_id)
            raise MissionLimitError(i18n.t("err_tentatives", max=self.max_attempts, mission=mission_id))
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
            raise ValueError(i18n.t("err_tache_introuvable", id=task_id))
        if self.commander.get_mode(task.project_id) != "autorise":
            raise PermissionDenied(i18n.t("err_autopilot_mode", projet=task.project_id))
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
