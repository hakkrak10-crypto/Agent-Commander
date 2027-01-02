"""Passerelle d'execution : seule voie vers le Sandbox (arret d'urgence + permission + journal)."""
from ai_commander.core.commander import Commander
from ai_commander.core.errors import SandboxError
from ai_commander.execution.sandbox import ExecResult, Sandbox

ACTION_RUN = "executer_commande"


class CommandGateway:
    def __init__(self, commander: Commander, sandbox: Sandbox):
        self.commander = commander
        self.sandbox = sandbox

    def stage_file(self, project_id: int, name: str, content: str) -> str:
        """Depose un fichier (ex. un livrable) dans le dossier de travail."""
        self.commander.ensure_running()
        path = self.sandbox.write_file(name, content)
        self.commander.store.log_event(project_id, "fichier_depose", name)
        return str(path.relative_to(self.sandbox.workspace))

    def reset_subdir(self, project_id: int, name: str) -> str:
        """Vide et recree le dossier d'un livrable : aucun fichier residuel d'une autre mission."""
        self.commander.ensure_running()
        return self.sandbox.reset_subdir(name)

    def run(self, project_id: int, argv: list[str]) -> ExecResult:
        self.commander.ensure_running()
        self.commander.require_permission(project_id, ACTION_RUN)
        label = " ".join(argv)
        try:
            result = self.sandbox.run(argv)
        except SandboxError as exc:
            self.commander.store.log_event(project_id, "commande_refusee", f"{label} ({exc})")
            raise
        detail = ""
        if result.timed_out:
            detail = " (delai depasse)"
        elif result.limit_reached:
            detail = f" ({result.limit_text})"
        self.commander.store.log_event(
            project_id, "commande_terminee",
            f"{label} -> code {result.returncode}{detail}",
        )
        return result
