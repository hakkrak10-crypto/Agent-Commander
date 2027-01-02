"""Execution controlee de commandes dans un dossier de travail.

Isolation par bubblewrap (bwrap) : le code ne voit que /usr en lecture seule et
son dossier de travail, sans reseau. Sans bwrap fonctionnel, l'execution est
refusee.

Plafonds, tous appliques a l'arbre lance : CPU, memoire, taille d'un fichier,
nombre de processus, espace disque total, nombre de fichiers, delai maximal.
Le noyau tient le CPU, la memoire et la taille d'un fichier (RLIMIT_CPU / AS /
FSIZE). Le nombre de processus, l'espace disque et le nombre de fichiers ne sont
pas exprimables par bwrap : un chien de garde mesure l'arbre et le dossier
visible pendant l'execution, et tue l'arbre entier des qu'un plafond est depasse.

Pourquoi pas RLIMIT_NPROC pour les processus : le noyau le compte par
identifiant utilisateur reel, pas par arbre. Pose avant bubblewrap, il empeche
bwrap lui-meme de demarrer des que l'utilisateur a deja ce nombre de processus
(« Creating new namespace failed: Resource temporarily unavailable ») ; pose plus
haut, il bloquerait les autres processus de l'utilisateur pendant l'execution.
Sans cgroups, il n'existe pas de plafond par arbre : c'est le chien de garde qui
le tient.

Ce n'est pas une machine virtuelle : le noyau reste partage.
Voir docs/SPEC-BAC-A-SABLE-LIMITES.md.
"""
import os
import re
import shutil
import resource
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ai_commander.config import settings
from ai_commander.core.errors import SandboxError

FORBIDDEN_FLAGS = {"-c", "-m"}
MEGABYTE = 1024 * 1024

# Delai entre deux mesures du chien de garde. Assez court pour surprendre une
# ecriture rapide, assez long pour ne pas peser sur une execution normale.
POLL_SECONDS = 0.005
# Une mesure complete du dossier (octets et fichiers) coute un parcours, donc
# proportionnel au nombre de fichiers. Tant que l'arbre est petit, on la refait a
# chaque mesure (5 ms) ; quand il grossit, on l'espace pour ne pas peser sur
# l'execution. Entre deux, l'espace libre de la machine donne l'alerte.
FULL_WALK_EVERY = 10
SMALL_TREE = 200
MEDIUM_TREE = 500
# Le chien de garde tue a 80 % du plafond de processus : il reste une marge
# avant la limite dure, donc la coupure arrive avant la saturation et la cause
# est lisible, au lieu d'une execution qui echoue sans dire pourquoi.
PROCESS_KILL_RATIO = 0.8

LIMIT_TEXTS = {
    "duree": "Delai maximal depasse",
    "processus": "Limite de processus atteinte",
    "disque": "Limite d'espace disque atteinte",
    "fichiers": "Limite de nombre de fichiers atteinte",
    "espace_libre": "Espace disque de la machine devenu insuffisant",
}


def _mo(value: int) -> str:
    return f"{value / MEGABYTE:.0f} Mo"


def free_bytes(path: Path) -> int:
    """Espace libre du systeme de fichiers qui porte ce dossier."""
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def tree_usage(root: Path) -> tuple[int, int]:
    """Octets et nombre de fichiers sous `root` (les liens ne sont pas suivis)."""
    total, count = 0, 0
    for current, _dirs, files in os.walk(root, onerror=lambda _exc: None):
        for name in files:
            try:
                total += os.lstat(os.path.join(current, name)).st_size
            except OSError:
                continue
            count += 1
    return total, count


def _children(pid: int) -> list[int]:
    """Pids des enfants directs d'un processus, lus dans /proc."""
    found: list[int] = []
    try:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
    except OSError:
        return found
    for task in tasks:
        try:
            raw = (task / "children").read_text(encoding="utf-8")
        except OSError:
            continue
        found.extend(int(value) for value in raw.split() if value.isdigit())
    return found


def descendants(pid: int) -> int:
    """Nombre de processus vivants sous `pid`.

    On ne parcourt que l'arbre qu'on a lance (fichier `children` de /proc), jamais
    les processus des autres utilisateurs : la mesure ne regarde que notre monde.
    """
    seen: set[int] = set()
    stack = [pid]
    while stack:
        for child in _children(stack.pop()):
            if child in seen or child == pid:
                continue
            seen.add(child)
            stack.append(child)
    return len(seen)


class _UsageWatch:
    """Chien de garde : mesure l'empreinte de l'arbre lance et nomme la limite atteinte.

    Le dossier surveille est celui que le bac a sable expose (le sous-dossier du
    livrable), pas la machine : on ne compte que ce que l'execution peut ecrire.
    """

    def __init__(self, root: Path, max_bytes: int, max_files: int,
                 min_free_bytes: int, max_processes: int):
        self.root = root
        self.max_bytes = max_bytes
        self.max_files = max_files
        self.min_free_bytes = min_free_bytes
        self.process_kill_at = max(2, int(max_processes * PROCESS_KILL_RATIO))
        self.pid: int | None = None
        self.reason: str | None = None
        self._files = 0
        self._free_at_start = free_bytes(root)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self, pid: int) -> None:
        self.pid = pid
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def _walk_interval(self) -> int:
        """Une mesure par N cycles : serree tant que l'arbre est petit."""
        if self._files < SMALL_TREE:
            return 1
        if self._files < MEDIUM_TREE:
            return 2
        return FULL_WALK_EVERY

    def _loop(self) -> None:
        tick = 0
        while not self._stop.wait(POLL_SECONDS):
            tick += 1
            try:
                reason = self.measure(full_walk=tick % self._walk_interval() == 0)
            except Exception:  # une mesure ratee ne doit pas arreter le chien de garde
                continue
            if reason is not None:
                self.reason = reason
                return

    def measure(self, full_walk: bool = True) -> str | None:
        """Nomme la limite depassee, ou None. Appelable hors du fil de mesure."""
        free = free_bytes(self.root)
        if free < self.min_free_bytes:
            return "espace_libre"
        # L'execution ne peut ecrire que dans le dossier visible (et dans un /tmp
        # en memoire borne par bwrap) : une chute de l'espace libre vient d'elle.
        if self._free_at_start - free > self.max_bytes:
            return "disque"
        if full_walk:
            used, files = tree_usage(self.root)
            self._files = files
            if used > self.max_bytes:
                return "disque"
            if files > self.max_files:
                return "fichiers"
        if self.pid is not None and descendants(self.pid) >= self.process_kill_at:
            return "processus"
        return None


@dataclass
class ExecResult:
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration: float
    limit_reached: str | None = None

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and self.limit_reached is None

    @property
    def limit_text(self) -> str:
        return LIMIT_TEXTS.get(self.limit_reached or "", "")


def _to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class Sandbox:
    def __init__(self, workspace: str | Path, allowlist: tuple[str, ...] = ("python3",),
                 timeout: int = 10, max_output: int = 5000, memory_mb: int = 512,
                 max_file_mb: int = 10, max_processes: int | None = None,
                 max_disk_mb: int | None = None, max_files: int | None = None,
                 min_free_mb: int | None = None):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.allowlist = allowlist
        self.timeout = timeout
        self.max_output = max_output
        self.memory_bytes = memory_mb * MEGABYTE
        self.max_file_bytes = max_file_mb * MEGABYTE
        self.max_processes = max_processes or settings.sandbox_max_processes()
        self.max_disk_bytes = (max_disk_mb or settings.sandbox_max_disk_mb()) * MEGABYTE
        self.max_files = max_files or settings.sandbox_max_files()
        self.min_free_bytes = (
            settings.sandbox_min_free_mb() if min_free_mb is None else min_free_mb) * MEGABYTE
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
                "--proc", "/proc", "--dev", "/dev", "--size", str(64 * 1024 * 1024), "--tmpfs", "/tmp",
                "--bind", str(self._visible(argv)), str(self._visible(argv)),
                "--chdir", str(self.workspace), "--"]
        return cmd + list(argv)

    def _visible(self, argv: list[str]) -> Path:
        """Seul dossier expose : le sous-dossier du script execute (un par livrable)."""
        if len(argv) > 1:
            script = (self.workspace / argv[1]).resolve()
            if script.is_file() and self.workspace in script.parents:
                parts = script.relative_to(self.workspace).parts
                if len(parts) > 1:
                    return self.workspace / parts[0]
        return self.workspace

    def _read_head(self, handle) -> str:
        handle.seek(0)
        return _to_text(handle.read(self.max_output * 4))[: self.max_output]

    def _probe_isolation(self) -> bool:
        """Verifie que bwrap demarre vraiment, et garde la raison d'un refus.

        La raison est reprise dans le message d'erreur : un bwrap trop ancien
        (sans --size) refusait l'execution avec un message muet, ce qui donnait
        l'impression que les tests d'isolation passaient alors qu'ils etaient
        ignores.
        """
        self._probe_error = ""
        if not self._bwrap:
            self._probe_error = "bwrap introuvable"
            return False
        try:
            proc = subprocess.run(self._wrap(["true"]), env={"PATH": "/usr/bin:/bin"},
                                  capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._probe_error = str(exc)
            return False
        if proc.returncode == 0:
            return True
        lines = _to_text(proc.stderr).strip().splitlines()
        self._probe_error = lines[-1] if lines else f"bwrap a rendu le code {proc.returncode}"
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

    def _check_room(self, visible: Path) -> None:
        """Refuse de demarrer si le dossier ou la machine n'ont plus de place.

        Une erreur claire vaut mieux qu'une execution qui echoue a mi-chemin en
        laissant des fichiers tronques.
        """
        free = free_bytes(visible)
        if free < self.min_free_bytes:
            raise SandboxError(
                f"Espace disque insuffisant : {_mo(free)} libres, il en faut au moins "
                f"{_mo(self.min_free_bytes)}. Execution refusee.")
        used, files = tree_usage(visible)
        if used > self.max_disk_bytes or files > self.max_files:
            raise SandboxError(
                f"Dossier de travail deja au-dela du plafond ({_mo(used)}, {files} fichiers ; "
                f"plafond {_mo(self.max_disk_bytes)}, {self.max_files} fichiers). "
                "Nettoie-le avant de relancer. Execution refusee.")

    def _limits(self):
        def apply():
            resource.setrlimit(resource.RLIMIT_CPU, (self.timeout + 1, self.timeout + 1))
            resource.setrlimit(resource.RLIMIT_AS, (self.memory_bytes, self.memory_bytes))
            resource.setrlimit(resource.RLIMIT_FSIZE, (self.max_file_bytes, self.max_file_bytes))
        return apply

    def run(self, argv: list[str]) -> ExecResult:
        self._check(argv)
        if not self.isolated:
            raise SandboxError(
                f"Isolation indisponible ({self._probe_error or 'bwrap inutilisable'}) : "
                "installe bubblewrap 0.8 ou plus recent. Execution refusee.")
        visible = self._visible(argv)
        self._check_room(visible)
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(self.workspace),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        start = time.monotonic()
        # Sorties ecrites sur disque (bornees par RLIMIT_FSIZE), jamais toutes en memoire.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            try:
                proc = subprocess.Popen(
                    self._wrap(argv), cwd=self.workspace, env=env, stdout=out, stderr=err,
                    shell=False, preexec_fn=self._limits(),
                )
            except FileNotFoundError as exc:
                raise SandboxError(f"Commande introuvable : {argv[0]}") from exc
            # Le chien de garde demarre apres le fork : preexec_fn ne doit pas
            # s'executer dans un processus ou un fil tourne deja.
            watch = _UsageWatch(visible, self.max_disk_bytes, self.max_files,
                                self.min_free_bytes, self.max_processes)
            watch.start(proc.pid)
            timed_out = False
            deadline = start + self.timeout
            try:
                while True:
                    if proc.poll() is not None:
                        break
                    if watch.reason is not None:
                        proc.kill()
                        break
                    if time.monotonic() >= deadline:
                        timed_out = True
                        proc.kill()
                        break
                    time.sleep(POLL_SECONDS)
            finally:
                watch.stop()
                if proc.poll() is None:
                    proc.kill()
            code = proc.wait()
            limit = "duree" if timed_out else watch.reason
            return ExecResult(
                argv=list(argv), returncode=code,
                stdout=self._read_head(out), stderr=self._read_head(err),
                timed_out=timed_out, duration=round(time.monotonic() - start, 2),
                limit_reached=limit,
            )
