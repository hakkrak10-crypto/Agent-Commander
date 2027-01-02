"""Moteur de verification : controle les livrables selon des criteres explicites.

Il ne croit jamais un producteur sur parole : l'annonce de succes est comparee
aux controles reellement effectues (spec 12).
"""
import ast
import re

from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.criteria import parse_criteria
from ai_commander.core import multifile
from ai_commander.core.errors import KnowledgeError, PermissionDenied, SandboxError
from ai_commander.core.models import Evaluation, MissionStatus, TaskStatus, ValidationStatus
from ai_commander.execution.command_gateway import ACTION_RUN, CommandGateway
from ai_commander.integrations.web import ACTION_WEB, WebGateway
from ai_commander.intelligence import research


def extract_code(content: str) -> str:
    """Si le livrable contient un bloc ```python, ne garde que le code."""
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", content, re.S)
    return m.group(1) if m else content


def _check(label: str, kind: str, result: str, observation: str) -> dict:
    return {"critere": label, "type": kind, "resultat": result, "observation": observation}


class VerificationEngine:
    def __init__(self, commander: Commander, gateway: CommandGateway | None = None,
                 web: WebGateway | None = None):
        self.commander = commander
        self.gateway = gateway
        self.web = web

    @property
    def store(self):
        return self.commander.store

    def evaluate(self, mission_id: int) -> Evaluation:
        self.commander.ensure_running()
        mission = self.store.get_mission(mission_id)
        if mission is None:
            raise ValueError(i18n.t("err_mission_introuvable", id=mission_id))
        deliverable = self.store.latest_deliverable(mission_id)
        if deliverable is None:
            raise ValueError(i18n.t("err_mission_sans_livrable", id=mission_id))
        task = self.store.get_task(mission.task_id)
        content = deliverable.content
        criteria = parse_criteria(task.acceptance_criteria)

        checks = [_check(
            "Livrable non vide", "auto", "ok" if content.strip() else "echec",
            f"{len(content.split())} mot(s)",
        )]
        for c in criteria:
            checks.append(self._run_criterion(c, deliverable, mission.project_id))

        defined = checks[1:]
        failed = any(c["resultat"] == "echec" for c in checks)
        oks = sum(1 for c in defined if c["resultat"] == "ok")
        unverified = sum(1 for c in defined if c["resultat"] == "non_verifiable")
        if failed:
            status = ValidationStatus.ECHEC
        elif not defined:
            status = ValidationStatus.NON_VERIFIABLE
        elif unverified == 0:
            status = ValidationStatus.CONTROLES_REUSSIS
        elif oks > 0:
            status = ValidationStatus.EXAMEN_PARTIEL
        else:
            status = ValidationStatus.NON_VERIFIABLE

        if deliverable.claimed_success and failed:
            coherence = "Le producteur annoncait un succes : NON confirme par les controles."
        elif deliverable.claimed_success:
            coherence = "Annonce de succes coherente avec les controles effectues."
        else:
            coherence = "Le producteur n'annoncait pas de succes."
        report = {
            "mission_id": mission_id,
            "livrable_version": deliverable.version,
            "controles": checks,
            "coherence": coherence,
            "jugement_humain": [c["critere"] for c in defined if c["type"] == "humain"],
        }
        evaluation_id = self.store.add_evaluation(deliverable.id, status, report)
        self.store.log_event(mission.project_id, "evaluation", f"mission #{mission_id} v{deliverable.version} : {status.value}")

        if status == ValidationStatus.ECHEC:
            self.store.update_mission(mission_id, status=MissionStatus.A_CORRIGER)
            self.commander.set_task_status(task.id, TaskStatus.A_CORRIGER)
        else:
            self.store.update_mission(mission_id, status=MissionStatus.A_VERIFIER)
            self.commander.set_task_status(task.id, TaskStatus.A_VERIFIER)
        return Evaluation(evaluation_id, deliverable.id, status, report, "")

    def _run_criterion(self, c, deliverable, project_id: int) -> dict:
        content = deliverable.content
        if c.kind == "contient":
            found = c.arg.lower() in content.lower()
            return _check(c.raw, "auto", "ok" if found else "echec",
                          "present" if found else f"« {c.arg} » est absent du livrable")
        if c.kind == "min_mots":
            n = len(content.split())
            ok = n >= int(c.arg)
            return _check(c.raw, "auto", "ok" if ok else "echec", f"{n} mot(s), minimum {c.arg}")
        if c.kind == "fichier":
            files = multifile.unpack(content)
            ok = c.arg in files
            return _check(c.raw, "auto", "ok" if ok else "echec",
                          f"{len(files)} fichier(s) : {', '.join(sorted(files)) or 'aucun'}")
        if c.kind == "python_valide":
            files = multifile.unpack(content)
            py = {k: v for k, v in files.items() if k.endswith(".py")} if files else {}
            if py:
                for path, code in sorted(py.items()):
                    try:
                        ast.parse(code)
                    except SyntaxError as exc:
                        return _check(c.raw, "auto", "echec",
                                      f"{path} ligne {exc.lineno} : {exc.msg}")
                return _check(c.raw, "auto", "ok",
                              f"syntaxe Python valide ({len(py)} fichier(s))")
            try:
                ast.parse(extract_code(content))
            except SyntaxError as exc:
                return _check(c.raw, "auto", "echec", f"Erreur de syntaxe ligne {exc.lineno} : {exc.msg}")
            return _check(c.raw, "auto", "ok", "syntaxe Python valide")
        if c.kind == "executer_ok":
            return self._execute(c, deliverable, project_id)
        if c.kind == "sources_min":
            try:
                n = len(research.domains(research.parse_claims(content)))
            except KnowledgeError as exc:
                return _check(c.raw, "auto", "echec", str(exc))
            return _check(c.raw, "auto", "ok" if n >= int(c.arg) else "echec",
                          f"{n} domaine(s) different(s), minimum {c.arg}")
        if c.kind == "citations_verifiees":
            return self._claims(c, deliverable, project_id)
        return _check(c.raw, "humain", "non_verifiable", "Jugement humain requis")

    def _claims(self, c, deliverable, project_id: int) -> dict:
        """Recharge chaque source et compare la citation mot pour mot (permission acceder_web)."""
        if self.web is None:
            return _check(c.raw, "auto", "non_verifiable", "Aucune passerelle web disponible")
        try:
            report = research.verify_claims(deliverable.content, self.web, project_id)
        except PermissionDenied:
            return _check(c.raw, "auto", "non_verifiable",
                          f"Permission « {ACTION_WEB} » non accordee : citations non verifiees")
        except KnowledgeError as exc:
            return _check(c.raw, "auto", "echec", str(exc))
        return _check(c.raw, "auto", "ok" if report["ok"] else "echec", report["resume"])

    def _execute(self, c, deliverable, project_id: int) -> dict:
        if self.gateway is None:
            return _check(c.raw, "auto", "non_verifiable", "Aucune passerelle d'execution disponible")
        try:
            # Dossier dedie et vide pour CE livrable : un fichier residuel d'une autre mission
            # ne peut pas masquer un livrable incomplet.
            prefix = self.gateway.reset_subdir(project_id, f"d{deliverable.id}")
            files = multifile.unpack(deliverable.content)
            if files:
                for path, body in sorted(files.items()):
                    self.gateway.stage_file(project_id, f"{prefix}/{path}", body)
                entry = "main.py" if "main.py" in files else next(
                    (k for k in sorted(files) if k.endswith(".py")), None)
                if entry is None:
                    return _check(c.raw, "auto", "echec", "Aucun fichier .py a executer")
                name = f"{prefix}/{entry}"
            else:
                name = self.gateway.stage_file(project_id, f"{prefix}/livrable.py", extract_code(deliverable.content))
            result = self.gateway.run(project_id, ["python3", name])
        except PermissionDenied:
            return _check(c.raw, "auto", "non_verifiable", f"Permission « {ACTION_RUN} » non accordee : execution non realisee")
        except SandboxError as exc:
            return _check(c.raw, "auto", "echec", f"Execution refusee : {exc}")
        if result.timed_out:
            return _check(c.raw, "auto", "echec", "Delai maximal depasse")
        if result.limit_reached:
            return _check(c.raw, "auto", "echec", result.limit_text)
        if result.ok:
            return _check(c.raw, "auto", "ok", f"code de sortie 0 ({result.duration}s)")
        tail = (result.stderr.strip().splitlines() or ["(aucune sortie d'erreur)"])[-1][:200]
        return _check(c.raw, "auto", "echec", f"code de sortie {result.returncode} : {tail}")


def correction_brief(evaluation: Evaluation) -> str:
    """Texte de correction construit uniquement a partir des ecarts observes."""
    failed = [c for c in evaluation.report["controles"] if c["resultat"] == "echec"]
    lines = [f"- {c['critere']} : {c['observation']}" for c in failed]
    return "Ecarts constates par les controles :\n" + "\n".join(lines)


def render_evaluation(evaluation: Evaluation) -> str:
    icons = {"ok": "[OK]    ", "echec": "[ECHEC] ", "non_verifiable": "[?]     "}
    r = evaluation.report
    lines = [i18n.t("eval_titre", version=r.get("livrable_version", "?"),
                    statut=evaluation.status.value)]
    for c in r.get("controles", []):
        lines.append(f"  {icons.get(c['resultat'], '')}{c['critere']} - {c['observation']}")
    if r.get("coherence"):
        lines.append(r["coherence"])
    if r.get("jugement_humain"):
        lines.append(i18n.t("eval_jugement", liste=" | ".join(r["jugement_humain"])))
    return "\n".join(lines)
