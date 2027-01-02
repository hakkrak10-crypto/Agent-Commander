"""Acces aux modeles de langage. Bibliotheque standard uniquement (urllib)."""
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

from ai_commander.config import settings
from ai_commander.core.errors import CommanderError


class LLMError(CommanderError):
    """Erreur d'appel a un modele de langage."""


@dataclass
class LLMResponse:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    estimated: bool = False  # tokens estimes (nombre de mots), pas comptes par le fournisseur


class LLMClient(Protocol):
    def complete(self, system: str, user: str, max_tokens: int = 2000) -> LLMResponse: ...


class AnthropicClient:
    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"
    offline = False  # appel facture par le fournisseur

    def __init__(self, api_key: str | None = None, model: str | None = None, timeout: int = 120):
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise LLMError("ANTHROPIC_API_KEY manquante : renseigne-la dans le fichier .env")
        self.model = model or settings.llm_model()
        self.timeout = timeout

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> LLMResponse:
        body = json.dumps({
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }).encode("utf-8")
        req = urllib.request.Request(
            self.URL, data=body, method="POST",
            headers={
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": self.VERSION,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise LLMError(f"API Anthropic : HTTP {exc.code} {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise LLMError(f"API Anthropic injoignable : {exc}") from exc
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResponse(text, usage.get("input_tokens", 0), usage.get("output_tokens", 0))


class GeminiClient:
    """Client Gemini (Google AI Studio, palier gratuit).

    Cle lue dans GEMINI_API_KEY. Si absente et que l'aide Muse
    (connecteur custom.gemini) est presente, l'appel passe par elle :
    la cle reste dans le coffre Muse, jamais dans .env ni en clair.
    """

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    offline = False  # appel facture par le fournisseur (meme via l'aide Muse)
    MUSE_HELPER = os.path.expanduser(
        "~/workspace/custom-connectors/custom.gemini/bin/gemini.py")

    def __init__(self, api_key: str | None = None, model: str | None = None, timeout: int = 120):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("AI_COMMANDER_MODEL", "gemini-3.5-flash-lite")
        if self.model.startswith("claude"):
            self.model = "gemini-3.5-flash-lite"
        self.timeout = timeout
        if not self.api_key and not os.path.isfile(self.MUSE_HELPER):
            raise LLMError("GEMINI_API_KEY manquante : renseigne-la dans le fichier .env")

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> LLMResponse:
        if not self.api_key:
            return self._complete_via_muse_helper(system, user, max_tokens)
        body = json.dumps({
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.URL.format(model=self.model), data=body, method="POST",
            headers={"content-type": "application/json", "x-goog-api-key": self.api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise LLMError(f"API Gemini : HTTP {exc.code} {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise LLMError(f"API Gemini injoignable : {exc}") from exc
        candidates = data.get("candidates")
        if not candidates:
            raise LLMError("API Gemini : reponse sans contenu (aucun candidat)")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts)
        usage = data.get("usageMetadata", {})
        return LLMResponse(text, usage.get("promptTokenCount", 0),
                           usage.get("candidatesTokenCount", 0))

    def _complete_via_muse_helper(self, system: str, user: str, max_tokens: int) -> LLMResponse:
        import subprocess
        import tempfile

        prompt = f"{system}\n\n{user}"
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8") as fh:
            fh.write(prompt)
            path = fh.name
        try:
            proc = subprocess.run(
                ["python3", self.MUSE_HELPER, "generate", "--model", self.model,
                 "--prompt-file", path, "--max-tokens", str(max_tokens)],
                capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LLMError(f"Aide Gemini Muse injoignable : {exc}") from exc
        finally:
            os.unlink(path)
        if proc.returncode != 0:
            raise LLMError(f"API Gemini : {proc.stderr.strip()[:300]}")
        return LLMResponse(proc.stdout.strip(), len(user.split()),
                           len(proc.stdout.split()), estimated=True)


def make_client() -> LLMClient:
    """Fournisseur choisi par AI_COMMANDER_PROVIDER (anthropic par defaut, ou gemini)."""
    provider = os.environ.get("AI_COMMANDER_PROVIDER", "anthropic").strip().lower()
    if provider == "gemini":
        return GeminiClient()
    return AnthropicClient()


class FakeLLM:
    """Modele factice pour les tests et le demonstrateur (aucun appel reseau)."""

    def __init__(self, responses: list[str] | Callable[[str, str], str], offline: bool = True):
        self.responses = responses
        self.offline = offline  # par defaut : aucun appel reseau, aucun cout
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> LLMResponse:
        self.calls.append((system, user))
        if callable(self.responses):
            text = self.responses(system, user)
        else:
            if not self.responses:
                raise LLMError("FakeLLM : plus de reponse prevue")
            text = self.responses.pop(0)
        return LLMResponse(text, tokens_in=len(user.split()), tokens_out=len(text.split()), estimated=True)


def is_billable(client: LLMClient) -> bool:
    """Vrai si l'appel peut couter de l'argent chez un fournisseur.

    Un modele factice (tests, demonstrateur) ne coute rien : le cout est connu, il vaut 0.
    """
    return not getattr(client, "offline", False)


def cost_of(response: LLMResponse, prices: tuple[float, float] | None = None) -> float:
    """Cout selon les prix donnes (catalogue), sinon ceux de .env (0 si non configures)."""
    return estimate_cost(response.tokens_in, response.tokens_out, prices)


def estimate_tokens(text: str) -> int:
    """Nombre de tokens estime par les mots : suffisant pour un controle de budget."""
    return len((text or "").split())


def estimate_cost(tokens_in: int, tokens_out: int, prices: tuple[float, float] | None = None) -> float:
    """Cout selon les prix en vigueur (par million de jetons, entree et sortie).

    `prices` vient du catalogue de modeles (`Commander.current_prices`). Sans lui, les prix
    de .env s'appliquent (AI_COMMANDER_PRICE_IN / _OUT, par million).

    Un appel facture se verifie AVANT de partir : la borne haute se calcule avec
    les tokens d'entree estimes et le plafond de tokens de sortie demande, jamais
    avec une sortie supposee courte.
    """
    price_in, price_out = prices if prices is not None else (settings.price_in(), settings.price_out())
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def estimate_call_cost(user_prompt: str, max_tokens: int,
                       prices: tuple[float, float] | None = None) -> float:
    """Borne haute du cout d'un appel : entree estimee + plafond de sortie."""
    return estimate_cost(estimate_tokens(user_prompt), max_tokens, prices)
