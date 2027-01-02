"""Erreurs metier d'AI COMMANDER. Toutes heritent de CommanderError."""


class CommanderError(Exception):
    """Erreur metier attendue (affichee proprement par le CLI)."""


class DependencyError(CommanderError):
    """Une tache ne peut pas avancer tant que ses prerequis ne sont pas valides."""


class PermissionDenied(CommanderError):
    """Action protegee sans autorisation approuvee."""


class BudgetExceeded(CommanderError):
    """Le budget du projet serait depasse."""


class CostUnknown(PermissionDenied):
    """Prix non configures : le cout de l'action est inconnu, donc rien ne demarre.

    Sous-classe de PermissionDenied : la meme porte que les autorisations, et l'autopilot
    s'arrete proprement au lieu de forcer.
    """


class StopActive(CommanderError):
    """L'arret d'urgence est actif."""


class MissionLimitError(CommanderError):
    """Nombre maximal de tentatives atteint."""


class ProducerError(CommanderError):
    """Erreur liee a un producteur ou a son adaptateur."""


class SandboxError(CommanderError):
    """Commande ou fichier refuse par l'environnement d'execution."""


class FetchError(CommanderError):
    """Lecture web refusee ou impossible : adresse interne, schema, type, taille, reseau.

    Levee avant tout envoi quand l'URL est refusee : aucune requete ne part.
    """


class KnowledgeError(CommanderError):
    """Document ou livrable de recherche illisible, invalide, ou format non pris en charge."""


class PlanError(CommanderError):
    """Plan propose invalide ou absent."""


class MemoryRefused(CommanderError):
    """Element refuse par la memoire (secret, trop long, regle de categorie)."""


class ChatError(CommanderError):
    """Mode conversation : message invalide, proposition absente ou non applicable."""
