"""Interface terminal : commande `commander`."""
import argparse
import sys
from dataclasses import dataclass

from ai_commander.config import settings
from ai_commander.core.commander import Commander
from ai_commander.core.errors import CommanderError
from ai_commander.core.models import TaskStatus
from ai_commander.execution.command_gateway import CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.integrations.llm import make_client
from ai_commander.intelligence import planner
from ai_commander.intelligence.chat import ChatEngine, render_history, render_reply
from ai_commander.intelligence.context_engine import LABELS, ContextEngine, render_reading
from ai_commander.intelligence.reporting import build_bilan, render_bilan
from ai_commander.memory.memory_service import RELIABILITY, SCOPES
from ai_commander.intelligence.evaluation import VerificationEngine, render_evaluation
from ai_commander.intelligence.resource_intelligence import producer_report, render_report
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import KINDS, ProducerRegistry


@dataclass
class Context:
    store: ProjectStore
    commander: Commander
    registry: ProducerRegistry
    engine: MissionEngine
    verifier: VerificationEngine


def build_context() -> Context:
    settings.load_dotenv()
    store = ProjectStore(settings.db_path())
    commander = Commander(store)
    registry = ProducerRegistry(store, llm_factory=make_client)
    gateway = CommandGateway(commander, Sandbox(settings.workspace_path()))
    return Context(store, commander, registry, MissionEngine(commander, registry),
                   VerificationEngine(commander, gateway))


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
    add("correct", "Preparer une correction apres un echec", ("mission_id", ID))
    add("deliverable", "Afficher le dernier livrable", ("mission_id", ID))
    add("missions", "Lister les missions", ("project_id", ID))
    add("cost", "Couts et consommation", ("project_id", ID))
    add("resources", "Comparer les producteurs", ("capability", {"nargs": "?", "default": None}))
    add("auth-request", "Demander une autorisation", ("project_id", ID), ("action", {}))
    add("auth-decide", "Approuver ou refuser", ("auth_id", ID), ("decision", {"choices": ["approve", "deny"]}))
    add("show", "Etat complet d'un projet", ("project_id", ID))
    add("log", "Journal d'un projet", ("project_id", ID))
    add("stop", "Arret d'urgence")
    add("resume", "Lever l'arret d'urgence")
    add("bilan", "Bilan honnete du projet", ("project_id", ID), ("--court", {"action": "store_true"}))
    add("mode-set", "Mode d'autonomie : assiste (defaut) ou autorise", ("project_id", ID),
        ("mode", {"choices": ["assiste", "autorise"]}))
    add("mode-show", "Afficher le mode d'autonomie", ("project_id", ID))
    add("grant", "Autorisation permanente par categorie (mode autorise)", ("project_id", ID), ("category", {}),
        ("--max-uses", {"type": int, "default": None}))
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
    print(f"=== Projet #{p.id} : {p.name} ===")
    if p.description:
        print(p.description)
    budget = "aucun" if s["budget"] is None else f"{s['budget']:.2f}"
    print(f"Budget : {budget} | depense : {s['depense']:.4f}")
    print("\nObjectifs :")
    for o in s["objectifs"] or ["(aucun)"]:
        print(f"  - {o}")
    print("Contraintes :")
    for c in s["contraintes"] or ["(aucune)"]:
        print(f"  - {c}")
    print("Taches :")
    for t in s["taches"] or []:
        deps = f"  [apres {t.depends_on}]" if t.depends_on else ""
        print(f"  #{t.id} [{t.status.value}] {t.title}{deps}")
    if not s["taches"]:
        print("  (aucune)")
    print("Missions :")
    for m in s["missions"] or []:
        print(f"  #{m.id} tache #{m.task_id} [{m.status.value}] tentative {m.attempt}")
    if not s["missions"]:
        print("  (aucune)")
    print("Autorisations :")
    for a in s["autorisations"] or []:
        print(f"  #{a.id} [{a.decision.value}] {a.action}")
    if not s["autorisations"]:
        print("  (aucune)")


def chat_interactive(chat: ChatEngine, project_id: int, session_id: int | None,
                     new_session: bool) -> None:
    """Conversation interactive : chaque reponse peut proposer une action, rien ne part sans /confirm."""
    session = chat.open_session(project_id, session_id, new_session)
    print(f"Conversation #{session.id} sur le projet {project_id}. "
          "/confirm pour appliquer, /cancel pour jeter, /quit pour sortir.")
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
                print("Applique : " + chat.confirm(session.id)["detail"])
            except (ValueError, CommanderError) as exc:
                print(f"Erreur : {exc}", file=sys.stderr)
            continue
        if line in ("/cancel", "/annuler"):
            try:
                chat.cancel(session.id)
                print("Proposition jetee.")
            except (ValueError, CommanderError) as exc:
                print(f"Erreur : {exc}", file=sys.stderr)
            continue
        try:
            print(render_reply(chat.send(project_id, line, session_id=session.id)))
        except (ValueError, CommanderError) as exc:
            print(f"Erreur : {exc}", file=sys.stderr)


def run(args: argparse.Namespace, ctx: Context) -> None:
    c, store = ctx.commander, ctx.store
    cmd = args.cmd
    if cmd == "project-create":
        p = c.create_project(args.name, args.description)
        print(f"Projet #{p.id} cree : {p.name}")
    elif cmd == "projects":
        for p in store.list_projects():
            print(f"#{p.id}  {p.name}  ({p.created_at})")
    elif cmd == "objective-add":
        c.add_objective(args.project_id, args.text)
        print("Objectif ajoute.")
    elif cmd == "constraint-add":
        c.add_constraint(args.project_id, args.text)
        print("Contrainte ajoutee.")
    elif cmd == "budget-set":
        c.set_budget(args.project_id, args.amount)
        print(f"Budget defini : {args.amount}")
    elif cmd == "task-add":
        deps = [int(x) for x in args.depends.split(",") if x.strip()]
        t = c.add_task(args.project_id, args.title, args.criteria, deps)
        print(f"Tache #{t.id} creee (prerequis : {t.depends_on or 'aucun'})")
    elif cmd == "task-status":
        t = c.set_task_status(args.task_id, TaskStatus(args.status))
        print(f"Tache #{t.id} -> {t.status.value}")
    elif cmd == "ready":
        tasks = c.ready_tasks(args.project_id)
        print("\n".join(f"#{t.id}  {t.title}" for t in tasks) or "Aucune tache prete.")
    elif cmd == "validate":
        t = c.validate_task(args.task_id, args.force)
        print(f"Tache #{t.id} validee.")
    elif cmd == "plan":
        plan = planner.propose_plan(make_client(), c, args.project_id)
        print(planner.render_plan(plan))
        print(f"\nPlan EN ATTENTE. Pour le creer : commander plan-accept {args.project_id}")
    elif cmd == "plan-show":
        print(planner.render_plan(planner.load_pending_plan(c, args.project_id)))
    elif cmd == "plan-accept":
        tasks = planner.accept_plan(c, args.project_id)
        print(f"{len(tasks)} taches creees.")
    elif cmd == "plan-reject":
        planner.reject_plan(c, args.project_id)
        print("Plan refuse.")
    elif cmd == "producer-add":
        caps = [x.strip() for x in args.capabilities.split(",") if x.strip()]
        pr = ctx.registry.register(args.name, args.kind, caps, args.cost)
        print(f"Producteur #{pr.id} declare : {pr.name} ({pr.kind})")
        print("Autorisation d'envoi a demander : " + send_action(pr.name))
    elif cmd == "producers":
        for pr in ctx.registry.list():
            print(f"#{pr.id} {pr.name} [{pr.kind}] capacites : {', '.join(pr.capabilities) or '-'} | cout estime/appel : {pr.est_cost_per_call}")
    elif cmd == "mission-create":
        m = ctx.engine.create_mission(args.task_id, args.producer)
        print(f"Mission #{m.id} creee (statut : {m.status.value})")
    elif cmd == "mission-run":
        d = ctx.engine.run_mission(args.mission_id)
        print(f"Livrable v{d.version} recu. Il n'est PAS verifie : lance « commander evaluate {args.mission_id} ».")
    elif cmd == "evaluate":
        print(render_evaluation(ctx.verifier.evaluate(args.mission_id)))
    elif cmd == "correct":
        m = ctx.engine.prepare_correction(args.mission_id)
        print(f"Correction preparee (tentative {m.attempt + 1}). Relance : commander mission-run {m.id}")
    elif cmd == "deliverable":
        d = store.latest_deliverable(args.mission_id)
        if d is None:
            raise ValueError("Aucun livrable pour cette mission")
        print(f"--- Livrable v{d.version} ---\n{d.content}")
    elif cmd == "missions":
        for m in store.list_missions(args.project_id):
            print(f"#{m.id} tache #{m.task_id} [{m.status.value}] tentative {m.attempt}")
    elif cmd == "cost":
        s = c.summary(args.project_id)
        budget = "aucun" if s["budget"] is None else f"{s['budget']:.4f}"
        print(f"Budget : {budget} | depense : {s['depense']:.4f}")
        for u in store.usage_by_producer(args.project_id):
            print(f"  {u['producteur']} : {u['appels']} appel(s), cout {u['cout']:.4f} ({u['estimes']} estime(s)), "
                  f"tokens {u['tokens_in']}/{u['tokens_out']}"
                  + (f" ({u['tokens_estimes']} appel(s) aux tokens ESTIMES)" if u['tokens_estimes'] else ""))
    elif cmd == "resources":
        print(render_report(producer_report(store, args.capability)))
    elif cmd == "auth-request":
        a = c.request_authorization(args.project_id, args.action)
        print(f"Autorisation #{a.id} demandee : {a.action} (en attente)")
    elif cmd == "auth-decide":
        a = c.decide_authorization(args.auth_id, args.decision == "approve")
        print(f"Autorisation #{a.id} : {a.decision.value}")
    elif cmd == "show":
        show_project(ctx, args.project_id)
    elif cmd == "log":
        for e in store.list_events(args.project_id):
            print(f"{e['created_at']}  {e['kind']}  {e['detail']}")
    elif cmd == "bilan":
        print(render_bilan(build_bilan(c, args.project_id), short=args.court))
    elif cmd == "mode-set":
        c.set_mode(args.project_id, args.mode)
        print(f"Mode du projet {args.project_id} : {args.mode}")
        if args.mode == "autorise":
            print("Rappel : l'autopilot ne valide jamais ; il s'arrete des qu'une autorisation, le budget ou la limite de tentatives manque.")
    elif cmd == "mode-show":
        print(c.get_mode(args.project_id))
    elif cmd == "grant":
        g = c.add_grant(args.project_id, args.category, args.max_uses)
        print(f"Autorisation permanente #{g.id} : {g.category} (max {g.max_uses or 'illimite'}). "
              f"Effective seulement en mode autorise (actuel : {c.get_mode(args.project_id)}).")
    elif cmd == "grants":
        for g in c.list_grants(args.project_id) or []:
            print(f"#{g.id} {g.category} | utilisations {g.uses}/{g.max_uses or 'illimite'}")
        if not c.list_grants(args.project_id):
            print("Aucune autorisation permanente active.")
    elif cmd == "grant-revoke":
        c.revoke_grant(args.grant_id)
        print("Autorisation permanente revoquee.")
    elif cmd == "autopilot":
        r = ctx.engine.autopilot(args.task_id, args.producer, ctx.verifier)
        print(f"Autopilot : {r['etat']} - {r['raison']}")
        for step in r["etapes"]:
            print(f"  - {step}")
        if r["etat"] == "pret_a_valider":
            print(f"A toi : commander deliverable {r['mission_id']} puis commander validate {args.task_id}")
    elif cmd == "memory-add":
        item, created = c.memory.remember(args.scope, args.content, args.project, kind=args.kind, topic=args.topic,
                                          source=args.source, reliability=args.reliability,
                                          ttl_hours=args.ttl_hours, durable=args.durable)
        print(f"Memoire #{item.id} {'creee' if created else 'deja presente (mise a jour)'} "
              f"[{item.scope}/{item.reliability}]" + (f", expire le {item.expires_at}" if item.expires_at else ""))
    elif cmd == "memory-list":
        items = c.memory.list_items(args.scope, args.project, include_inactive=args.all)
        for i in items:
            print(f"#{i.id} [{i.scope}/{i.reliability}] {i.content[:90]}" + (f"  (expire {i.expires_at})" if i.expires_at else ""))
        if not items:
            print("Memoire vide pour ce filtre.")
    elif cmd == "memory-show":
        i = c.memory.get(args.item_id)
        print(f"#{i.id} [{i.scope}] projet={i.project_id} sujet={i.topic} genre={i.kind}\n"
              f"provenance : {i.source} | fiabilite : {i.reliability} | cree {i.created_at} | maj {i.updated_at} | "
              f"expire {i.expires_at or 'jamais'} | archive {i.archived} | remplace #{i.supersedes}\n\n{i.content}")
    elif cmd == "memory-recall":
        found = c.memory.recall(args.query, args.project, require_match=bool(args.query))
        for i, score in found:
            print(f"#{i.id} ({score}) [{i.scope}/{i.reliability}] {i.content[:100]}")
        if not found:
            print("Rien de pertinent.")
    elif cmd == "memory-correct":
        i = c.memory.correct(args.item_id, args.content, args.reliability)
        print(f"Memoire #{i.id} corrigee.")
    elif cmd == "memory-obsolete":
        c.memory.mark_obsolete(args.item_id)
        print("Element marque comme depasse (conserve, non utilise).")
    elif cmd == "memory-delete":
        c.memory.delete(args.item_id)
        print("Element supprime.")
    elif cmd == "memory-purge":
        r = c.memory.purge_expired()
        print(f"{r['supprimes']} supprime(s), {r['archives']} archive(s).")
    elif cmd == "memory-conflicts":
        groups = c.memory.conflicts(args.project)
        for g in groups:
            print("Conflit sur le sujet « " + str(g[0].topic) + " » : " + " | ".join(f"#{i.id} [{i.reliability}] {i.content[:60]}" for i in g))
        if not groups:
            print("Aucune information contradictoire.")
    elif cmd == "context":
        engine = ContextEngine(c.memory)
        reading = engine.analyze(args.text, args.project, persist=not args.no_save)
        print(render_reading(reading))
    elif cmd == "context-correct":
        ContextEngine(c.memory).correct(args.item_id, args.label)
        print("Indice contextuel corrige.")
    elif cmd == "chat":
        chat = ChatEngine(c, ctx.engine)
        if args.message is not None:
            print(render_reply(chat.send(args.project_id, args.message,
                                         session_id=args.session, new_session=args.new)))
        else:
            chat_interactive(chat, args.project_id, args.session, args.new)
    elif cmd == "chat-confirm":
        print("Applique : " + ChatEngine(c, ctx.engine).confirm(args.session_id)["detail"])
    elif cmd == "chat-cancel":
        ChatEngine(c, ctx.engine).cancel(args.session_id)
        print("Proposition jetee.")
    elif cmd == "chat-show":
        messages = store.list_chat_messages(args.session_id)
        print(render_history(messages) or "Conversation vide.")
        pending = ChatEngine(c, ctx.engine).pending_action(args.session_id)
        if pending is not None:
            print(f"Proposition en attente : {pending.summary or pending.type} "
                  f"(commander chat-confirm {args.session_id})")
    elif cmd == "chat-sessions":
        sessions = store.list_chat_sessions(args.project_id)
        for sess in sessions:
            print(f"#{sess.id}  langue {sess.language or '-'}  {sess.created_at} -> {sess.updated_at}")
        if not sessions:
            print("Aucune conversation.")
    elif cmd == "stop":
        c.set_stopped(True)
        print("ARRET D'URGENCE actif : plus aucune mission ni commande ne partira.")
    elif cmd == "resume":
        c.set_stopped(False)
        print("Reprise : arret d'urgence leve.")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "demo":
        from ai_commander.interfaces.cli.demo import run_demo
        run_demo().store.close()
        return 0
    ctx = build_context()
    try:
        run(args, ctx)
        return 0
    except (ValueError, CommanderError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    finally:
        ctx.store.close()


if __name__ == "__main__":
    sys.exit(main())
