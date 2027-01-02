"""Catalogue des producteurs : profils en base, adaptateurs construits a la demande."""
from typing import Callable

from ai_commander.core.errors import ProducerError
from ai_commander.core.models import Producer
from ai_commander.integrations import model_catalog
from ai_commander.integrations.llm import LLMClient
from ai_commander.memory.project_store import ProjectStore
from ai_commander.producers.adapters import KiroProducer, LLMProducer, MuseProducer, SimulatedProducer
from ai_commander.producers.contracts import ProducerAdapter

KINDS = ("simulated", "llm", "kiro", "muse")


class ProducerRegistry:
    def __init__(self, store: ProjectStore, llm_factory: Callable[[], LLMClient] | None = None):
        self.store = store
        self.llm_factory = llm_factory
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

    def adapter_for(self, name: str) -> ProducerAdapter:
        if name in self._adapters:
            return self._adapters[name]
        profile = self.get_profile(name)
        if profile.kind == "simulated":
            adapter: ProducerAdapter = SimulatedProducer(profile.est_cost_per_call)
        elif profile.kind == "llm":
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
        self._adapters[name] = adapter
        return adapter
