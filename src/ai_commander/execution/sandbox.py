"""Execution controlee de commandes dans un dossier de travail.

Isolation par bubblewrap (bwrap) : le code ne voit que /usr en lecture seule et
son dossier de travail, sans reseau. Sans bwrap fonctionnel, l'execution est
refusee. Limites CPU / memoire / fichier et delai maximal en plus. Ce n'est pas
une machine virtuelle : le noyau reste partage.
"""
import os
import re
import shutil
import resource
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from ai_commander.core.errors import SandboxError

FORBIDDEN_FLAGS = {"-c", "-m"}


@dataclass
class ExecResult:
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration: float

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


def _to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class Sandbox:
    def __init__(self, workspace: str | Path, allowlist: tuple[str, ...] = ("python3",),
                 timeout: int = 10, max_output: int = 5000, memory_mb: int = 512):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.allowlist = allowlist
        self.timeout = timeout
        self.max_output = max_output
        self.memory_bytes = memory_mb * 1024 * 1024
        self._bwrap = shutil.which("bwrap")
        self.isolated = self._probe_isolation()
        self.network_isolated = self.isolated

    def _wrap(self, argv: list[str]) -> list[str]:
        cmd = [self._bwrap, "--unshare-all", "--die-with-parent", "--new-session",
               "--ro-bind", "/usr", "/usr"]
        for d in ("/bin", "/lib", "/lib64"):
            if os.path.islink(d):
                cmd += ["--symlink", os.readlink(d), d]
            elif os.path.isdir(d):
                cmd += ["--ro-bind", d, d]
        cmd += ["--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache",
                "--ro-bind-try", "/etc/alternatives", "/etc/alternatives",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--bind", str(self.workspace), str(self.workspace),
                "--chdir", str(self.workspace), "--"]
        return cmd + list(argv)

    def _probe_isolation(self) -> bool:
        if not self._bwrap:
            return False
        try:
            proc = subprocess.run(self._wrap(["true"]), env={"PATH": "/usr/bin:/bin"},
                                  capture_output=True, timeout=5)
            return proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def write_file(self, name: str, content: str) -> Path:
        parts = name.replace("\\", "/").split("/")
        if (not parts or len(name) > 200 or any(
                not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", part)
                for part in parts)):
            raise SandboxError(f"Nom de fichier refuse : {name!r}")
        path = (self.workspace / Path(*parts)).resolve()
        if self.workspace not in path.parents:
            raise SandboxError(f"Chemin hors du dossier de travail refuse : {name!r}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def reset_subdir(self, name: str) -> str:
        """Recree un sous-dossier vide du dossier de travail (isole les livrables entre eux)."""
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", name):
            raise SandboxError(f"Nom de dossier refuse : {name!r}")
        target = (self.workspace / name).resolve()
        if target.parent != self.workspace:
            raise SandboxError(f"Dossier hors du dossier de travail refuse : {name!r}")
        if target.exists():
            shutil.rmtree(target)
        target.mkdir()
        return name

    def _inside_workspace(self, arg: str) -> bool:
        p = Path(arg)
        resolved = p.resolve() if p.is_absolute() else (self.workspace / p).resolve()
        return resolved == self.workspace or self.workspace in resolved.parents

    def _check(self, argv: list[str]) -> None:
        if not argv:
            raise SandboxError("Commande vide")
        if argv[0] not in self.allowlist:
            raise SandboxError(f"Commande non autorisee : {argv[0]} (autorisees : {', '.join(self.allowlist)})")
        for arg in argv[1:]:
            if arg in FORBIDDEN_FLAGS:
                raise SandboxError(f"Option refusee : {arg} (seuls les fichiers du dossier de travail s'executent)")
            if ("/" in arg or ".." in arg) and not self._inside_workspace(arg):
                raise SandboxError(f"Chemin hors du dossier de travail refuse : {arg}")

    def _limits(self):
        def apply():
            resource.setrlimit(resource.RLIMIT_CPU, (self.timeout + 1, self.timeout + 1))
            resource.setrlimit(resource.RLIMIT_AS, (self.memory_bytes, self.memory_bytes))
            resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 1024 * 1024, 10 * 1024 * 1024))
        return apply

    def run(self, argv: list[str]) -> ExecResult:
        self._check(argv)
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(self.workspace),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        if not self.isolated:
            raise SandboxError("Isolation indisponible : installe bubblewrap (bwrap). Execution refusee.")
        start = time.monotonic()
        try:
            real_argv = self._wrap(argv)
            proc = subprocess.run(
                real_argv, cwd=self.workspace, env=env, capture_output=True, timeout=self.timeout,
                shell=False, preexec_fn=self._limits(),
            )
            code, out, err, timed_out = proc.returncode, proc.stdout, proc.stderr, False
        except subprocess.TimeoutExpired as exc:
            code, out, err, timed_out = None, exc.stdout, exc.stderr, True
        except FileNotFoundError as exc:
            raise SandboxError(f"Commande introuvable : {argv[0]}") from exc
        return ExecResult(
            argv=list(argv), returncode=code,
            stdout=_to_text(out)[: self.max_output], stderr=_to_text(err)[: self.max_output],
            timed_out=timed_out, duration=round(time.monotonic() - start, 2),
        )
