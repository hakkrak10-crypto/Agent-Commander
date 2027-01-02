"""Catalogue de modeles : la liste (instantane Hermes, MIT) et les prix reels (API OpenRouter).

Deux sources, deux roles, jamais confondus :

- `model-catalog.json`, copie a l'identique depuis le depot `hermes-agent` (MIT, Nous Research),
  donne la LISTE des identifiants et le DEFAUT de chaque fournisseur. C'est un instantane date :
  il ne se met pas a jour tout seul, et il ne dit ni prix, ni taille de contexte, ni capacite
  declaree. Sa provenance et sa licence sont dans `MODEL-CATALOG.md`, a cote.
- l'API OpenRouter (`/api/v1/models`) donne les PRIX et le support des appels d'outils. Elle est
  lue par la passerelle web (`integrations/web.py`), donc derriere la permission « acceder_web »
  et avec ses protections (SSRF, redirections, taille, duree). La lecture est EXPLICITE
  (`commander modeles-rafraichir`) et le resultat est mis en cache en base avec sa date :
  rien ne part tout seul a chaque execution.

Un identifiant absent du catalogue est refuse, avec les identifiants proches : c'est un garde-fou
contre une faute de frappe, pas une liste de ce qui existe chez le fournisseur.

Un modele sans prix reste a cout inconnu. 0 n'est pas un prix : la convention du depot est que
0 veut dire « non renseigne ». Un prix nul n'est donc pas enregistre, et la regle du cout inconnu
(`Commander.ensure_known_cost`) s'applique sans changement.
"""
import difflib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ai_commander import i18n
from ai_commander.config import settings
from ai_commander.core.errors import CommanderError

CATALOG_PATH = Path(__file__).with_name("model-catalog.json")
CATALOG_SOURCE = ("https://github.com/hakkrak10-crypto/hermes-agent-fork/blob/main/"
                  "website/static/api/model-catalog.json")
CATALOG_LICENSE = "MIT, Copyright (c) 2025 Nous Research"
CATALOG_SNAPSHOT = "2027-01-02"          # date de la copie dans ce depot, pas celle du fichier source
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
PRICE_PROVIDER = "openrouter"
SELECTED_KEY = "model:selected"
PROJECT_KEY = "model:project:{id}"
TASK_KEY = "model:task:{id}"
SUGGESTIONS = 3
# Fournisseurs pour lesquels ce depot a un client. Un modele d'un autre fournisseur est
# refuse au lancement, avec la raison : mieux vaut un refus net qu'un appel invente.
CALLABLE_PROVIDERS = ("openrouter",)


class CatalogError(CommanderError):
    """Catalogue illisible, identifiant inconnu, ou reponse de prix inattendue."""


@dataclass(frozen=True)
class ModelEntry:
    id: str
    description: str = ""
    is_default: bool = False


@dataclass(frozen=True)
class Provider:
    name: str
    display_name: str
    note: str
    models: tuple[ModelEntry, ...]

    @property
    def default(self) -> str | None:
        for entry in self.models:
            if entry.is_default:
                return entry.id
        return None


@dataclass(frozen=True)
class Catalog:
    version: int
    updated_at: str
    providers: dict[str, Provider]
    snapshot_at: str = CATALOG_SNAPSHOT
    source: str = CATALOG_SOURCE
    license: str = CATALOG_LICENSE

    def ids(self) -> list[str]:
        return [entry.id for provider in self.providers.values() for entry in provider.models]

    def find(self, model_id: str) -> tuple[str, ModelEntry] | None:
        """(fournisseur, entree) pour cet identifiant, ou None. Le premier trouve gagne."""
        for name, provider in self.providers.items():
            for entry in provider.models:
                if entry.id == model_id:
                    return name, entry
        return None


def load_catalog(path: str | Path | None = None) -> Catalog:
    """Lit l'instantane. Leve CatalogError si le fichier manque ou n'a pas la forme attendue."""
    target = Path(path) if path is not None else CATALOG_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CatalogError(i18n.t("err_catalogue", detail=f"{target} : {exc.strerror or exc}")) from exc
    except json.JSONDecodeError as exc:
        raise CatalogError(i18n.t("err_catalogue", detail=f"{target} : {exc.msg}")) from exc
    if not isinstance(data, dict):
        raise CatalogError(i18n.t("err_catalogue", detail=f"{target} : objet JSON attendu"))
    raw_providers = data.get("providers")
    if not isinstance(raw_providers, dict) or not raw_providers:
        raise CatalogError(i18n.t("err_catalogue", detail=f"{target} : « providers » absent ou vide"))
    providers: dict[str, Provider] = {}
    for name, raw in raw_providers.items():
        if not isinstance(raw, dict) or not isinstance(raw.get("models"), list) or not raw["models"]:
            raise CatalogError(i18n.t("err_catalogue",
                                      detail=f"{target} : fournisseur « {name} » sans liste de modeles"))
        entries: list[ModelEntry] = []
        seen: set[str] = set()
        for item in raw["models"]:
            model_id = str(item.get("id", "")).strip() if isinstance(item, dict) else ""
            if not model_id:
                raise CatalogError(i18n.t("err_catalogue",
                                          detail=f"{target} : modele sans identifiant chez « {name} »"))
            if model_id in seen:
                raise CatalogError(i18n.t("err_catalogue",
                                          detail=f"{target} : identifiant en double « {model_id} »"))
            seen.add(model_id)
            entries.append(ModelEntry(model_id, str(item.get("description", "") or ""),
                                      bool(item.get("default"))))
        meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        providers[name] = Provider(name, str(meta.get("display_name", "") or name),
                                   str(meta.get("note", "") or ""), tuple(entries))
    try:
        version = int(data.get("version", 0))
    except (TypeError, ValueError):
        version = 0
    return Catalog(version, str(data.get("updated_at", "") or ""), providers)


# ---- identifiants
def suggestions(model_id: str, ids: list[str] | None = None, limit: int = SUGGESTIONS) -> list[str]:
    """Identifiants proches d'un identifiant inconnu : orthographe d'abord, puis nom de modele."""
    known = ids if ids is not None else load_catalog().ids()
    known = list(dict.fromkeys(known))       # un identifiant present chez deux fournisseurs ne compte qu'une fois
    close = difflib.get_close_matches(model_id, known, n=limit, cutoff=0.6)
    if len(close) < limit:
        tail = model_id.split("/")[-1].strip().lower()
        extra = [i for i in known if i not in close and tail and tail in i.lower()]
        close += extra[:limit - len(close)]
    return close


def resolve(model_id: str, catalog: Catalog | None = None) -> tuple[str, ModelEntry]:
    """Identifiant -> (fournisseur, entree). Refuse un identifiant absent du catalogue."""
    cat = catalog or load_catalog()
    cleaned = (model_id or "").strip()
    found = cat.find(cleaned) if cleaned else None
    if found is not None:
        return found
    proches = suggestions(cleaned, cat.ids())
    raise CatalogError(i18n.t("err_modele_inconnu", modele=cleaned or i18n.t("liste_vide"),
                              proches=", ".join(proches) or i18n.t("liste_vide")))


# ---- choix du modele (en base : il survit d'une execution a l'autre)
def selected(store) -> tuple[str, str] | None:
    raw = store.get_setting(SELECTED_KEY)
    if not raw or "|" not in raw:
        return None
    provider, _, model_id = raw.partition("|")
    if not provider or not model_id:
        return None
    return provider, model_id


def selected_model(store) -> str | None:
    found = selected(store)
    return found[1] if found else None


def select(store, model_id: str, catalog: Catalog | None = None,
           require_tools: bool = False) -> tuple[str, ModelEntry]:
    """Choisit le modele global. Un identifiant inconnu est refuse (jamais devine)."""
    provider, entry = _select_checked(store, model_id, catalog, require_tools)
    store.set_setting(SELECTED_KEY, f"{provider}|{entry.id}")
    return provider, entry


def clear_selection(store) -> None:
    store.delete_setting(SELECTED_KEY)


# ---- modeles enregistres a la main
def registered(store) -> list[dict]:
    """Modeles declares par l'utilisateur, hors instantane, tries par identifiant."""
    return store.list_custom_models()


def registered_ids(store) -> list[str]:
    return [row["model_id"] for row in registered(store)]


def register(store, model_id: str, provider: str = PRICE_PROVIDER,
             price_in: float | None = None, price_out: float | None = None,
             supports_tools: bool | None = None, free: bool = False) -> dict:
    """Enregistre un modele a la main : identifiant, fournisseur, prix et outils facultatifs.

    Un fournisseur sans client ici est refuse (aucun appel ne pourrait partir). Un identifiant
    deja present dans l'instantane est refuse aussi : il s'y trouve deja, avec ses prix reels.

    `free=True` est une declaration explicite : le modele est gratuit, prix 0 connus. Sans elle,
    un prix declare a 0 reste « non renseigne » (un 0 de declaration n'est pas un prix publie),
    et le modele est a cout inconnu. Les deux cas ne se confondent jamais.
    """
    cleaned = (model_id or "").strip()
    if not cleaned:
        raise CatalogError(i18n.t("err_modele_inconnu", modele=i18n.t("liste_vide"),
                                  proches=i18n.t("liste_vide")))
    provider = (provider or PRICE_PROVIDER).strip().lower()
    ensure_callable(provider, cleaned)
    if load_catalog().find(cleaned) is not None:
        raise CatalogError(i18n.t("err_modele_deja_instantane", modele=cleaned))
    if free and (price_in is not None or price_out is not None):
        raise CatalogError(i18n.t("err_gratuit_et_prix"))
    if (price_in is None) != (price_out is None):
        raise CatalogError(i18n.t("err_prix_incomplet"))
    entree = 0.0 if free else _per_million_declared(price_in)
    sortie = 0.0 if free else _per_million_declared(price_out)
    store.add_custom_model(cleaned, provider, entree, sortie, supports_tools, free=free)
    return store.get_custom_model(cleaned)


def unregister(store, model_id: str) -> bool:
    return store.delete_custom_model((model_id or "").strip())


def _per_million_declared(value) -> float | None:
    """Prix declare par l'utilisateur : positif, sinon « non renseigne » (0 n'est pas un prix)."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CatalogError(i18n.t("err_prix_incomplet")) from exc
    return number if number > 0 else None


def resolve_known(store, model_id: str, catalog: Catalog | None = None) -> tuple[str, str]:
    """(fournisseur, identifiant) pour un modele de l'instantane OU enregistre a la main."""
    cleaned = (model_id or "").strip()
    custom = store.get_custom_model(cleaned) if cleaned else None
    if custom is not None:
        return custom["provider"], custom["model_id"]
    cat = catalog or load_catalog()
    found = cat.find(cleaned) if cleaned else None
    if found is not None:
        return found[0], found[1].id
    proches = suggestions(cleaned, list(dict.fromkeys(cat.ids() + registered_ids(store))))
    raise CatalogError(i18n.t("err_modele_inconnu", modele=cleaned or i18n.t("liste_vide"),
                              proches=", ".join(proches) or i18n.t("liste_vide")))


def declared_prices(store, model_id: str) -> tuple[float, float] | None:
    """Prix declares a la main pour ce modele, ou None."""
    row = store.get_custom_model(model_id)
    if row is None:
        return None
    if row["free"]:
        return (0.0, 0.0)        # declare gratuit : un prix connu, qui vaut 0
    if row["price_in"] is None or row["price_out"] is None:
        return None
    if row["price_in"] <= 0 or row["price_out"] <= 0:
        return None
    return float(row["price_in"]), float(row["price_out"])


# ---- choix par tache et par projet
def selected_for_project(store, project_id: int) -> tuple[str, str] | None:
    raw = store.get_setting(PROJECT_KEY.format(id=project_id))
    return _stored(raw)


def selected_for_task(store, task_id: int) -> tuple[str, str] | None:
    raw = store.get_setting(TASK_KEY.format(id=task_id))
    return _stored(raw)


def _stored(raw: str | None) -> tuple[str, str] | None:
    if not raw or "|" not in raw:
        return None
    provider, _, model_id = raw.partition("|")
    return (provider, model_id) if provider and model_id else None


def select_for_project(store, project_id: int, model_id: str,
                       catalog: Catalog | None = None, require_tools: bool = False) -> tuple[str, ModelEntry]:
    provider, entry = _select_checked(store, model_id, catalog, require_tools)
    store.set_setting(PROJECT_KEY.format(id=project_id), f"{provider}|{entry.id}")
    return provider, entry


def select_for_task(store, task_id: int, model_id: str,
                    catalog: Catalog | None = None, require_tools: bool = False) -> tuple[str, ModelEntry]:
    provider, entry = _select_checked(store, model_id, catalog, require_tools)
    store.set_setting(TASK_KEY.format(id=task_id), f"{provider}|{entry.id}")
    return provider, entry


def clear_for_project(store, project_id: int) -> None:
    store.delete_setting(PROJECT_KEY.format(id=project_id))


def clear_for_task(store, task_id: int) -> None:
    store.delete_setting(TASK_KEY.format(id=task_id))


def _select_checked(store, model_id: str, catalog: Catalog | None,
                    require_tools: bool) -> tuple[str, ModelEntry]:
    provider, identifiant = resolve_known(store, model_id, catalog)
    if require_tools:
        ensure_tools_supported(store, identifiant)
    return provider, ModelEntry(identifiant)


def resolve_for(store, project_id: int | None = None,
                task_id: int | None = None) -> tuple[str, str, str] | None:
    """Modele qui s'applique : (portee, fournisseur, identifiant), ou None si aucun choix.

    La regle tient en une ligne : la tache l'emporte sur le projet, le projet sur le choix
    global. Aucun apprentissage, aucune ponderation : le choix le plus precis gagne.
    """
    if task_id is not None:
        found = selected_for_task(store, task_id)
        if found is not None:
            provider, identifiant = resolve_known(store, found[1])
            return "tache", provider, identifiant
    if project_id is not None:
        found = selected_for_project(store, project_id)
        if found is not None:
            provider, identifiant = resolve_known(store, found[1])
            return "projet", provider, identifiant
    found = selected(store)
    if found is not None:
        provider, identifiant = resolve_known(store, found[1])
        return "choix", provider, identifiant
    return None


# ---- ce que le modele sait faire
def ensure_callable(provider: str, model_id: str) -> None:
    """Refuse un modele dont le fournisseur n'a pas de client ici (aucun appel invente)."""
    if provider in CALLABLE_PROVIDERS:
        return
    raise CatalogError(i18n.t("err_fournisseur_sans_client", fournisseur=provider, modele=model_id))


def is_free(store, model_id: str) -> bool:
    """Vrai si le fournisseur publie ce modele a 0 (gratuit), faux sinon.

    Un modele sans prix n'est pas gratuit : il n'a pas de ligne, et son cout est inconnu.
    """
    custom = store.get_custom_model(model_id)
    if custom is not None and custom["free"]:
        return True
    row = store.get_model_price(model_id)
    return bool(row and row["free"])


def tools_support(store, model_id: str) -> bool | None:
    """Support des appels d'outils : declare, sinon lu dans les prix en cache, sinon inconnu."""
    custom = store.get_custom_model(model_id)
    if custom is not None and custom["supports_tools"] is not None:
        return bool(custom["supports_tools"])
    row = store.get_model_price(model_id)
    if row is None:
        return None
    return bool(row["supports_tools"])


def ensure_tools_supported(store, model_id: str) -> None:
    """Refuse un modele dont le support des outils est absent ou inconnu, avec la raison."""
    support = tools_support(store, model_id)
    if support is True:
        return
    if support is False:
        raise CatalogError(i18n.t("err_modele_sans_outils", modele=model_id))
    raise CatalogError(i18n.t("err_outils_inconnus", modele=model_id))


# ---- prix reels (API OpenRouter, cache en base)
def _per_million(value) -> float | None:
    """Prix par jeton (chaine de l'API) -> prix par million de jetons.

    Un 0 publie par le fournisseur EST un prix : il vaut 0, et le modele est gratuit (marque
    `free` sur la ligne). Un prix absent ou illisible n'est pas un prix : None, donc cout
    inconnu. Les deux cas ne se melangent jamais.
    """
    if value is None or value == "":
        return None
    try:
        per_token = float(value)
    except (TypeError, ValueError):
        return None
    if per_token < 0:
        return None
    return per_token * 1_000_000


def parse_openrouter(payload: bytes | str) -> list[dict]:
    """Reponse /api/v1/models -> lignes {model_id, price_in, price_out, supports_tools}."""
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CatalogError(i18n.t("err_prix_reponse", detail="JSON illisible")) from exc
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise CatalogError(i18n.t("err_prix_reponse", detail="liste « data » absente ou vide"))
    out: list[dict] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id", "")).strip()
        if not model_id:
            continue
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        params = item.get("supported_parameters")
        price_in = _per_million(pricing.get("prompt"))
        price_out = _per_million(pricing.get("completion"))
        out.append({
            "model_id": model_id,
            "price_in": price_in,
            "price_out": price_out,
            "free": price_in == 0.0 and price_out == 0.0,   # publie a 0 des deux cotes
            "supports_tools": isinstance(params, list) and "tools" in params,
        })
    if not out:
        raise CatalogError(i18n.t("err_prix_reponse", detail="aucun modele identifiable"))
    return out


def refresh_prices(store, web, project_id: int, url: str = OPENROUTER_MODELS_URL) -> dict:
    """Lit les prix chez OpenRouter et les met en cache. Tout ou rien : rien n'est ecrit si la
    reponse est inexploitable. Aucune lecture automatique ailleurs : c'est la seule voie."""
    fetched = web.fetch(url, project_id)          # permission « acceder_web » + journal + protections
    rows = parse_openrouter(fetched.body)
    priced = [r for r in rows if r["price_in"] is not None and r["price_out"] is not None]
    if not priced:
        raise CatalogError(i18n.t("err_prix_aucun", detail=f"{len(rows)} modele(s), aucun prix"))
    catalog = load_catalog()
    outside = 0
    for row in priced:
        found = catalog.find(row["model_id"])
        row["provider"] = found[0] if found else PRICE_PROVIDER
        if found is None:
            outside += 1
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    store.replace_model_prices(priced, fetched_at=fetched_at, source=url)
    return {"total": len(rows), "priced": len(priced), "sans_prix": len(rows) - len(priced),
            "gratuits": len([r for r in priced if r["free"]]),
            "hors_instantane": outside, "date": fetched_at}


# ---- ce que le calcul de cout utilise
def prices_for(store, model_id: str) -> tuple[float, float] | None:
    """(entree, sortie) par million pour ce modele, ou None si aucun prix utilisable.

    Les prix declares a la main pour un modele enregistre passent avant ceux du fournisseur :
    c'est la declaration de l'utilisateur qui fait foi pour son modele.
    """
    declared = declared_prices(store, model_id)
    if declared is not None:
        return declared
    row = store.get_model_price(model_id)
    if row is None:
        return None
    if row["free"]:
        return (0.0, 0.0)        # gratuit : un prix connu, qui vaut 0
    if row["price_in"] > 0 and row["price_out"] > 0:
        return float(row["price_in"]), float(row["price_out"])
    return None


def mission_prices(store, model_id: str) -> tuple[float, float]:
    """Prix d'un appel route vers ce modele : ceux du cache, sinon (0, 0).

    Jamais ceux de .env : ils decrivent le fournisseur par defaut, pas celui-ci. Un modele
    gratuit rend (0, 0) parce que c'est son prix ; un modele sans prix rend aussi (0, 0), mais
    la regle du cout inconnu l'a deja arrete avant l'appel (`prices_known`).
    """
    found = prices_for(store, model_id)
    return found if found is not None else (0.0, 0.0)


def effective_prices(store) -> tuple[float, float]:
    """Prix du calcul de cout : la table du catalogue pour le modele choisi, sinon ceux de .env.

    Aucun prix n'est invente : si le modele choisi n'a pas de prix en cache, les prix de .env
    reprennent la main, et s'ils manquent aussi le cout reste inconnu.
    """
    chosen = selected_model(store)
    if chosen:
        found = prices_for(store, chosen)
        if found is not None:
            return found
    return settings.price_in(), settings.price_out()


def prices_known(store) -> bool:
    """Vrai si un couple de prix utilisable existe : catalogue pour le modele choisi, sinon .env."""
    chosen = selected_model(store)
    if chosen and prices_for(store, chosen) is not None:
        return True
    return settings.prices_configured()


def price_basis(store) -> dict:
    """D'ou viennent les prix en vigueur, pour l'affichage : catalogue, .env, ou aucun."""
    chosen = selected_model(store)
    if chosen:
        row = store.get_model_price(chosen)
        if row and (row["free"] or (row["price_in"] > 0 and row["price_out"] > 0)):
            return {"source": "catalogue", "modele": chosen, "entree": float(row["price_in"]),
                    "sortie": float(row["price_out"]), "date": row["fetched_at"],
                    "gratuit": bool(row["free"])}
    if settings.prices_configured():
        return {"source": "env", "entree": settings.price_in(), "sortie": settings.price_out()}
    return {"source": "aucun"}
