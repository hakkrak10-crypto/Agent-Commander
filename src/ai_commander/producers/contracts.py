"""Formats internes communs entre le CORE et les producteurs (spec 10.4)."""
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass
class MissionRequest:
    mission_id: int
    brief: str
    acceptance_criteria: str
    should_stop: Callable[[], bool] | None = None  # arret d'urgence (attentes longues)


@dataclass
class MissionResult:
    content: str
    claimed_success: bool = True
    cost: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_estimated: bool = False  # vrai si les tokens sont une estimation (pas un comptage du fournisseur)


class ProducerAdapter(Protocol):
    def send(self, request: MissionRequest) -> MissionResult: ...
