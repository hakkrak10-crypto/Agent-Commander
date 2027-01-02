"""Catalogue des producteurs : profils en base, adaptateurs construits a la demande."""
from typing import Callable

from ai_commander.core.errors import ProducerError
from ai_commander.core.models import Producer
from ai_commander.integrations import model_catalog
from ai_commander.integrations.llm import LLMClient, openrouter_client
from ai_commander.memory.project_store import ProjectStore
from ai_commander.producers.adapters import KiroProducer, LLMProducer, MuseProducer, SimulatedProducer
from ai_commander.producers.contracts import ProducerAdapter

KINDS = ("simulated", "llm", "kiro", "muse")


class ProducerRegistry:
    """Profils en base, adaptateurs construits a la demande.

    Deux fabriques de clients : `llm_factory` pour le fournisseur de .env (Anthropic ou Gemini,
    comme avant) et `model_factory` pour un identifiant du catalogue, servi par OpenRouter. Un
    adaptateur est garde par couple (producteur, modele) : deux taches d'un meme projet peuvent
    donc partir sur deux modeles differents sans se marcher dessus.
    """

    def __init__(self, store: ProjectStore, llm_factory: Callable[[], LLMClient] | None = None,
                 model_factory: Callable[[str], LLMClient] | None = None):
        self.store = store
        self.llm_factory = llm_factory
        self.model_factory = model_factory or openrouter_client
        self._adapters: dict[str, ProducerAdapter] = {}

    def register(self, name: str, kind: str, capabilities: list[str], est_cost: float = 0.0) -> Producer:
        if kind not in KINDS:
            raise ProducerError(f"Type de producteur non pris en charge : {kind} (disponibles : {', '.join(KINDS)})")
        if self.store.get_producer_by_name(name) is not None:
            raise ProducerError(f"Le producteur « {name} » existe deja")
        producer_id = self.store.add_producer(name, kind, capabilities, est_cost)
        return self.store.get_producer(producer_id)

    def list(self) -> list[Producer]:
        return self.store.list_producers()

    def get_profile(self, name: str) -> Producer:
        producer = self.store.get_producer_by_name(name)
        if producer is None:
            raise ValueError(f"Producteur « {name} » introuvable (voir « commander producers »)")
        return producer

    def set_adapter(self, name: str, adapter: ProducerAdapter) -> None:
        """Injecte un adaptateur (tests, producteurs personnalises)."""
        self._adapters[name] = adapter

    def adapter_for(self, name: str, model_id: str | None = None) -> ProducerAdapter:
        """Adaptateur du producteur, pour un modele precis quand il y en a un.

        `model_id` ne concerne que les producteurs « llm » : les autres (kiro, muse, simule)
        ne parlent a aucun modele, et le choix ne les transforme pas.
        """
        key = f"{name}|{model_id or ''}"
        if key in self._adapters:
            return self._adapters[key]
        if model_id is None and name in self._adapters:   # adaptateur injecte (tests, sur mesure)
            return self._adapters[name]
        profile = self.get_profile(name)
        if profile.kind == "simulated":
            adapter: ProducerAdapter = SimulatedProducer(profile.est_cost_per_call)
        elif profile.kind == "llm":
            if model_id:
                adapter = LLMProducer(self.model_factory(model_id), model_id=model_id,
                                      prices=lambda m=model_id: model_catalog.mission_prices(self.store, m))
            else:
                if self.llm_factory is None:
                    raise ProducerError("Aucun client LLM configure")
                adapter = LLMProducer(self.llm_factory(),
                                      prices=lambda: model_catalog.effective_prices(self.store))
        elif profile.kind == "kiro":
            adapter = KiroProducer()
        elif profile.kind == "muse":
            adapter = MuseProducer()
        else:
            raise ProducerError(f"Type de producteur non pris en charge : {profile.kind}")
        self._adapters[key] = adapter
        return adapter
