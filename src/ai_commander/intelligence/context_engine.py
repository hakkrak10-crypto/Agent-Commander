"""Contexte emotionnel (prompt « Consolidation », section 6).

MODULE VOLONTAIREMENT ISOLE : il n'importe ni le CORE, ni les autorisations, ni l'execution.
Il ne produit que des indices prudents (avec niveau de confiance) et des suggestions
d'adaptation du TON et du DETAIL. Il ne peut modifier aucune permission, aucun mode
d'autonomie, aucune regle de securite, et ne prend jamais une decision a la place de
l'utilisateur.

Principes appliques :
- seuls des marqueurs explicites sont pris en compte (pas les majuscules, la brievete,
  les fautes ou un ton direct) ;
- une critique technique n'est pas une emotion ;
- les formulations negatives ne sont pas interpretees (ambiguite signalee) ;
- les signaux contradictoires ou faibles donnent « indetermine » ;
- l'etat n'est memorise que sous forme d'un libelle temporaire (4 h), sans citation du
  message, supprimable ou corrigeable par l'utilisateur ; jamais d'etiquette permanente.

C'est une heuristique par lexique francais : elle se trompe, d'ou les niveaux de confiance.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from ai_commander.memory.memory_service import MemoryService

LABELS = (
    "frustration", "irritation", "satisfaction", "soulagement", "urgence",
    "hesitation", "deception", "fatigue", "besoin_simplicite",
)
MIN_CONFIDENCE = 0.5

# (motif sur texte normalise sans accents, poids). Poids 1.0 = marqueur explicite ; 0.6 = indice indirect.
LEXICON: dict[str, list[tuple[str, float]]] = {
    "frustration": [
        (r"\bj en ai marre\b", 1.0), (r"\bfrustr\w+", 1.0), (r"\bj en peux plus\b", 1.0),
        (r"\btoujours la meme erreur\b", 0.6), (r"\bencore la meme erreur\b", 0.6),
        (r"\bne marche toujours pas\b", 0.6), (r"\bmarche toujours pas\b", 0.6),
        (r"\btourne en rond\b", 0.6), (r"\bj y arrive toujours pas\b", 0.6),
    ],
    "irritation": [
        (r"\bca m enerve\b", 1.0), (r"\benerve\w*", 1.0), (r"\bagace\w*", 1.0), (r"\bras le bol\b", 1.0),
        (r"\bfurieux\b", 1.0), (r"\binsupportable\b", 1.0), (r"\bca suffit\b", 0.8),
    ],
    "satisfaction": [
        (r"\bparfait\b", 1.0), (r"\bgenial\b", 1.0), (r"\bexcellent\b", 1.0), (r"\bbravo\b", 1.0),
        (r"\bimpeccable\b", 1.0), (r"\bravi\b", 1.0), (r"\bcontent\b", 0.8), (r"\btres bien\b", 0.6),
        (r"\bca marche\b", 0.6), (r"\bsuper\b", 0.8),
    ],
    "soulagement": [(r"\bouf\b", 1.0), (r"\bsoulage\w*", 1.0), (r"\bca y est\b", 0.8), (r"\benfin\b", 0.8)],
    "urgence": [
        (r"\burgent\w*", 1.0), (r"\bau plus vite\b", 1.0), (r"\ble plus vite possible\b", 1.0),
        (r"\btout de suite\b", 0.8), (r"\bdeadline\b", 0.8), (r"\bdate limite\b", 0.8),
        (r"\bdemain matin\b", 0.6), (r"\bvite\b", 0.6), (r"\bpresse\b", 0.8),
    ],
    "hesitation": [
        (r"\bj hesite\b", 1.0), (r"\bje doute\b", 1.0), (r"\bje ne sais pas\b", 0.8), (r"\bje sais pas\b", 0.8),
        (r"\bpas sur\b", 0.6), (r"\bpeut etre\b", 0.6), (r"\btu en penses quoi\b", 0.8),
        (r"\bje me demande si\b", 0.8),
    ],
    "deception": [
        (r"\bdecu\w*", 1.0), (r"\bdommage\b", 0.8), (r"\bje m attendais a mieux\b", 1.0),
        (r"\bpas ce que j attendais\b", 1.0),
    ],
    "fatigue": [
        (r"\bfatigue\w*", 1.0), (r"\bepuise\w*", 1.0), (r"\bje suis perdu\b", 1.0),
        (r"\btrop de choses\b", 0.8), (r"\bc est trop long\b", 0.8),
    ],
    "besoin_simplicite": [
        (r"\bplus simple\b", 1.0), (r"\bexplique simplement\b", 1.0), (r"\ben resume\b", 0.8),
        (r"\bsans details\b", 1.0), (r"\bjuste dis moi\b", 0.8), (r"\bfais court\b", 1.0),
        (r"\btrop complique\b", 1.0), (r"\breponse courte\b", 1.0),
    ],
}
POSITIVE = {"satisfaction", "soulagement"}
NEGATIVE = {"frustration", "irritation", "deception", "fatigue"}
NEGATORS = re.compile(r"\b(pas|jamais|aucun|aucune|sans|nullement)\b")

HINTS_NOTE = "Ces indices n'adaptent que le ton et le detail : permissions, modes et controles de securite restent inchanges."


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[’'`]", " ", text)


@dataclass
class ContextSignal:
    label: str
    confidence: float


@dataclass
class AdaptationHints:
    tone: str = "neutre et clair"
    detail: str = "normal"
    pace: str = "normal"
    actions_first: bool = False
    check_before_repeating: bool = False
    explain_options_without_deciding: bool = False
    note: str = HINTS_NOTE


@dataclass
class ContextReading:
    signals: list[ContextSignal] = field(default_factory=list)
    ambiguous: bool = False
    explanation: str = ""
    hints: AdaptationHints = field(default_factory=AdaptationHints)


def _confidence(total_weight: float) -> float:
    return round(min(0.9, 0.3 + 0.4 * total_weight), 2)


def _hints_for(signals: list[ContextSignal]) -> AdaptationHints:
    h = AdaptationHints()
    labels = {s.label for s in signals}
    if "urgence" in labels:
        h.actions_first, h.detail, h.pace = True, "bref", "direct"
    if labels & {"frustration", "irritation"}:
        h.tone, h.check_before_repeating, h.detail = "calme et factuel", True, "bref"
    if "deception" in labels:
        h.tone = "factuel : nommer la limite concrete sans minimiser"
    if "hesitation" in labels:
        h.explain_options_without_deciding, h.detail = True, "explicatif (options, avantages, risques)"
    if labels & {"fatigue", "besoin_simplicite"}:
        h.detail, h.pace = "bref", "etapes courtes"
    if labels & POSITIVE and not labels & NEGATIVE:
        h.tone = "efficace, sans flatterie"
    return h


class ContextEngine:
    def __init__(self, memory: MemoryService | None = None):
        self.memory = memory

    def analyze(self, text: str, project_id: int | None = None, persist: bool = True) -> ContextReading:
        norm = " ".join(normalize(text or "").split())
        found: dict[str, float] = {}
        negated = False
        for label, patterns in LEXICON.items():
            for pattern, weight in patterns:
                for m in re.finditer(pattern, norm):
                    clause = re.split(r"[.!?;,]", norm[:m.start()])[-1]
                    if NEGATORS.search(clause[-30:]):
                        negated = True
                        continue
                    found[label] = found.get(label, 0.0) + weight
                    break  # un motif compte une fois
        signals = sorted(
            (ContextSignal(label, _confidence(w)) for label, w in found.items() if _confidence(w) >= MIN_CONFIDENCE),
            key=lambda s: s.confidence, reverse=True,
        )
        weak = [label for label, w in found.items() if _confidence(w) < MIN_CONFIDENCE]
        labels = {s.label for s in signals}
        conflict = bool(labels & POSITIVE and labels & NEGATIVE)
        ambiguous = negated or conflict or (bool(weak) and not signals)

        if conflict:
            explanation = "Signaux contradictoires : aucune conclusion, ton neutre conserve."
            signals = []
        elif negated and not signals:
            explanation = "Formulation negative : interpretation non retenue (indetermine)."
        elif not signals and weak:
            explanation = "Indices trop faibles : indetermine."
        elif not signals:
            explanation = "Aucun marqueur emotionnel explicite : neutre (le ton direct, les majuscules ou la brievete ne comptent pas)."
        else:
            explanation = "Indices possibles, pas des certitudes : " + ", ".join(
                f"{s.label} (confiance {s.confidence})" for s in signals[:2])
        reading = ContextReading(
            signals=signals[:2], ambiguous=ambiguous, explanation=explanation,
            hints=_hints_for(signals[:2]) if not ambiguous else AdaptationHints(),
        )
        if persist and self.memory is not None:
            for s in reading.signals:
                self.memory.remember(
                    "contexte", f"Signal contextuel possible : {s.label} (confiance {s.confidence})",
                    project_id, kind="etat_temporaire", source="analyse automatique", reliability="hypothese",
                )
        return reading

    def correct(self, item_id: int, label: str) -> None:
        """Correction par l'utilisateur : « neutre » supprime l'indice, sinon il est remplace."""
        if self.memory is None:
            raise ValueError("Memoire indisponible")
        if label == "neutre":
            self.memory.delete(item_id)
        elif label in LABELS:
            self.memory.correct(item_id, f"Interpretation corrigee par l'utilisateur : {label}", reliability="verifie")
        else:
            raise ValueError(f"Etat inconnu : {label} (disponibles : neutre, {', '.join(LABELS)})")


def render_reading(reading: ContextReading) -> str:
    h = reading.hints
    lines = [reading.explanation]
    if reading.signals:
        lines.append("Adaptation suggeree : ton " + h.tone + " | detail " + h.detail + " | rythme " + h.pace)
        if h.actions_first:
            lines.append("  - commencer par l'action ou la decision a prendre")
        if h.check_before_repeating:
            lines.append("  - verifier ce qui a deja ete tente avant de repeter une etape")
        if h.explain_options_without_deciding:
            lines.append("  - expliquer options et consequences ; la decision reste a l'utilisateur")
    lines.append(h.note)
    return "\n".join(lines)
