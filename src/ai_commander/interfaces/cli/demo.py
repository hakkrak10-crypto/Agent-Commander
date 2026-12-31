"""Demonstrateur de reference (spec section 21) : chaine complete sans cle API.

Un LLM factice propose le plan, un producteur simule realise les missions (avec
une premiere tentative imparfaite), le moteur de verification controle et une
correction est preparee. Les approbations de l'utilisateur sont SIMULEES ici.
"""
import json
import tempfile
from typing import Callable

from ai_commander.core.commander import Commander
from ai_commander.core.models import TaskStatus
from ai_commander.execution.command_gateway import ACTION_RUN, CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.integrations.llm import FakeLLM
from ai_commander.intelligence import planner
from ai_commander.intelligence.evaluation import VerificationEngine, render_evaluation
from ai_commander.intelligence.reporting import build_bilan, render_bilan
from ai_commander.intelligence.resource_intelligence import producer_report, render_report
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry

SCRIPTED_PLAN = {
    "strategie": "Fixer d'abord les exigences, puis produire un script de demarrage verifiable.",
    "risques": ["Exigences trop vagues", "Script non executable"],
    "taches": [
        {"titre": "Rediger les exigences", "criteres": ["contient: public cible", "contient: ecrans", "min_mots: 5"], "depend_de": []},
        {"titre": "Ecrire le script de demarrage", "criteres": ["python_valide", "executer_ok", "contient: bonjour"], "depend_de": [1]},
    ],
}


def run_demo(out: Callable[[str], None] = print) -> Commander:
    def step(n: int, title: str) -> None:
        out(f"\n=== Etape {n} - {title} ===")

    store = ProjectStore(":memory:")
    commander = Commander(store)
    workspace = tempfile.mkdtemp(prefix="ai_commander_demo_")
    gateway = CommandGateway(commander, Sandbox(workspace))
    registry = ProducerRegistry(store)
    engine = MissionEngine(commander, registry)
    verifier = VerificationEngine(commander, gateway)

    step(1, "L'utilisateur decrit son projet")
    project = commander.create_project("Application educative", "Apprendre les lettres aux enfants")
    commander.add_objective(project.id, "Un premier ecran fonctionnel")
    commander.add_constraint(project.id, "Budget limite")
    commander.set_budget(project.id, 10.0)
    out(f"Projet #{project.id} cree, budget 10.0")

    step(2, "Le CORE propose une strategie (LLM factice)")
    llm = FakeLLM([json.dumps(SCRIPTED_PLAN)])
    plan = planner.propose_plan(llm, commander, project.id)
    out(planner.render_plan(plan))

    step(3, "L'utilisateur valide le plan")
    tasks = planner.accept_plan(commander, project.id)
    out(f"{len(tasks)} taches creees (validation simulee)")

    step(4, "Producteur et autorisations")
    registry.register("producteur-simule", "simulated", ["redaction", "code"], est_cost=0.5)
    for action in (send_action("producteur-simule"), ACTION_RUN):
        auth = commander.request_authorization(project.id, action)
        commander.decide_authorization(auth.id, approve=True)
        out(f"Autorisation approuvee (simulee) : {action}")

    for task in tasks:
        out(f"\n--- Tache #{task.id} : {task.title} ---")
        commander.set_task_status(task.id, TaskStatus.PRETE)
        mission = engine.create_mission(task.id, "producteur-simule")
        step(5, f"Mission #{mission.id} envoyee et livrable collecte")
        deliverable = engine.run_mission(mission.id)
        out(f"Livrable v{deliverable.version} recu (le producteur annonce un succes, rien n'est encore verifie)")
        step(6, "Verification")
        evaluation = verifier.evaluate(mission.id)
        out(render_evaluation(evaluation))
        attempts = 1
        while evaluation.status.value == "echec" and attempts < 3:
            step(7, "Correction proposee a partir des ecarts observes")
            engine.prepare_correction(mission.id)
            deliverable = engine.run_mission(mission.id)
            evaluation = verifier.evaluate(mission.id)
            out(render_evaluation(evaluation))
            attempts += 1
        commander.validate_task(task.id)
        out(f"Tache #{task.id} validee par l'utilisateur (validation simulee)")

    step(8, "Etat final, couts et continuite")
    summary = commander.summary(project.id)
    for t in summary["taches"]:
        out(f"  #{t.id} [{t.status.value}] {t.title}")
    out(f"Depense : {summary['depense']:.2f} / budget {summary['budget']:.2f}")
    out("\nIntelligence des ressources :")
    out(render_report(producer_report(store)))
    out("\nJournal (extrait) :")
    for e in store.list_events(project.id)[-6:]:
        out(f"  {e['kind']}  {e['detail']}")
    out("\nBilan honnete :")
    out(render_bilan(build_bilan(commander, project.id), short=True))
    out("\nMemoire strategique (apprise des corrections) :")
    for item in commander.memory.list_items("strategique", project.id):
        out(f"  [{item.reliability}] {item.content}")
    return commander
