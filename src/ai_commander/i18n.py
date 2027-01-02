"""Langue de l'interface : les messages de la CLI suivent la langue de la conversation en cours.

Regles :
- francais par defaut ; une conversation deja commencee sur le projet impose sa langue ;
- langues traduites : fr, en, ar (les autres codes retombent sur le francais) ;
- la conversation elle-meme (mode chat) repond dans la langue du dernier message, quelle
  qu'elle soit : c'est le modele qui la choisit, pas ce catalogue ;
- les faits stockes en base (rapports d'evaluation, journal, memoire) restent en francais :
  une donnee enregistree ne change pas de langue apres coup. Seule la presentation est traduite.
"""
import re
from datetime import datetime, timezone

DEFAULT_LANGUAGE = "fr"
LANGUAGES = ("fr", "en", "ar")

# Codes rendus par un modele ou par l'utilisateur -> langue du catalogue.
ALIASES = {
    "fr": "fr", "fra": "fr", "fre": "fr", "francais": "fr", "français": "fr",
    "en": "en", "eng": "en", "english": "en", "anglais": "en",
    "ar": "ar", "ara": "ar", "arabe": "ar", "arabic": "ar", "ary": "ar", "darija": "ar",
}

_current = DEFAULT_LANGUAGE


def normalize_language(code: str | None) -> str | None:
    """Code de langue -> langue du catalogue, ou None si elle n'est pas traduite.

    Accepte les variantes regionales (en-GB, ar-MA, fr_FR) : la langue de base suffit.
    """
    if not code:
        return None
    cleaned = str(code).strip().lower()[:12]
    found = ALIASES.get(cleaned)
    if found:
        return found
    return ALIASES.get(re.split(r"[-_]", cleaned)[0])



def set_language(code: str | None) -> str:
    """Fixe la langue courante. Retourne celle qui sera vraiment utilisee."""
    global _current
    _current = normalize_language(code) or DEFAULT_LANGUAGE
    return _current


def current_language() -> str:
    return _current


def resolve_language(store, project_id: int | None = None, session_id: int | None = None) -> str:
    """Langue de la conversation en cours : la session demandee, sinon la derniere du projet."""
    if session_id is not None:
        session = store.get_chat_session(session_id)
        if session is not None and session.language:
            return normalize_language(session.language) or DEFAULT_LANGUAGE
    if project_id is not None:
        session = store.latest_chat_session(project_id)
        if session is not None and session.language:
            return normalize_language(session.language) or DEFAULT_LANGUAGE
    return DEFAULT_LANGUAGE


def t(key: str, **params) -> str:
    """Message traduit. Repli : langue courante, puis francais, puis la cle elle-meme."""
    entry = CATALOG.get(key)
    if entry is None:
        return key
    text = entry.get(_current) or entry[DEFAULT_LANGUAGE]
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):
        return text


def missing_translations() -> list[str]:
    """Cles qui n'ont pas les trois langues (verifie par un test)."""
    return sorted(key for key, entry in CATALOG.items()
                  if any(not entry.get(lang) for lang in LANGUAGES))


def placeholders(text: str) -> set[str]:
    """Champs {..} d'un modele de message (verifie par un test)."""
    import re
    return set(re.findall(r"\{(\w+)", text))


CATALOG: dict[str, dict[str, str]] = {
    # ---- generique
    "erreur": {
        "fr": "Erreur : {message}",
        "en": "Error: {message}",
        "ar": "خطأ: {message}",
    },
    "liste_vide": {"fr": "(aucun)", "en": "(none)", "ar": "(لا شيء)"},
    "liste_vide_f": {"fr": "(aucune)", "en": "(none)", "ar": "(لا شيء)"},
    "aucun_prerequis": {"fr": "aucun", "en": "none", "ar": "لا شيء"},

    # ---- projet
    "projet_cree": {
        "fr": "Projet #{id} cree : {nom}",
        "en": "Project #{id} created: {nom}",
        "ar": "أُنشئ المشروع #{id}: {nom}",
    },
    "projet_ligne": {
        "fr": "#{id}  {nom}  ({date})",
        "en": "#{id}  {nom}  ({date})",
        "ar": "#{id}  {nom}  ({date})",
    },
    "projet_titre": {
        "fr": "=== Projet #{id} : {nom} ===",
        "en": "=== Project #{id}: {nom} ===",
        "ar": "=== المشروع #{id}: {nom} ===",
    },
    "objectif_ajoute": {"fr": "Objectif ajoute.", "en": "Objective added.", "ar": "أُضيف الهدف."},
    "contrainte_ajoutee": {"fr": "Contrainte ajoutee.", "en": "Constraint added.", "ar": "أُضيف القيد."},
    "budget_defini": {
        "fr": "Budget defini : {montant}",
        "en": "Budget set: {montant}",
        "ar": "حُدِّدت الميزانية: {montant}",
    },
    "budget_aucun": {"fr": "aucun", "en": "none", "ar": "لا شيء"},
    "budget_ligne": {
        "fr": "Budget : {budget} | depense : {depense}",
        "en": "Budget: {budget} | spent: {depense}",
        "ar": "الميزانية: {budget} | المصروف: {depense}",
    },
    "label_objectifs": {"fr": "Objectifs :", "en": "Objectives:", "ar": "الأهداف:"},
    "label_contraintes": {"fr": "Contraintes :", "en": "Constraints:", "ar": "القيود:"},
    "label_taches": {"fr": "Taches :", "en": "Tasks:", "ar": "المهام:"},
    "label_missions": {"fr": "Missions :", "en": "Missions:", "ar": "البعثات:"},
    "label_autorisations": {"fr": "Autorisations :", "en": "Authorizations:", "ar": "التصاريح:"},
    "aucune_tache": {"fr": "  (aucune)", "en": "  (none)", "ar": "  (لا شيء)"},
    "aucune_mission": {"fr": "  (aucune)", "en": "  (none)", "ar": "  (لا شيء)"},
    "aucune_autorisation": {"fr": "  (aucune)", "en": "  (none)", "ar": "  (لا شيء)"},

    # ---- taches
    "tache_creee": {
        "fr": "Tache #{id} creee (prerequis : {prerequis})",
        "en": "Task #{id} created (depends on: {prerequis})",
        "ar": "أُنشئت المهمة #{id} (المتطلبات: {prerequis})",
    },
    "tache_ligne": {"fr": "#{id}  {titre}", "en": "#{id}  {titre}", "ar": "#{id}  {titre}"},
    "tache_apres": {"fr": "  [apres {deps}]", "en": "  [after {deps}]", "ar": "  [بعد {deps}]"},
    "tache_statut": {
        "fr": "Tache #{id} -> {statut}",
        "en": "Task #{id} -> {statut}",
        "ar": "المهمة #{id} -> {statut}",
    },
    "aucune_tache_prete": {"fr": "Aucune tache prete.", "en": "No task ready.", "ar": "لا توجد مهمة جاهزة."},
    "tache_validee": {"fr": "Tache #{id} validee.", "en": "Task #{id} validated.", "ar": "تم التحقق من المهمة #{id}."},

    # ---- plan
    "plan_strategie": {"fr": "Strategie : {strategie}", "en": "Strategy: {strategie}", "ar": "الاستراتيجية: {strategie}"},
    "plan_non_precisee": {"fr": "(non precisee)", "en": "(not specified)", "ar": "(غير محددة)"},
    "plan_risques": {"fr": "Risques :", "en": "Risks:", "ar": "المخاطر:"},
    "plan_taches": {"fr": "Taches proposees :", "en": "Proposed tasks:", "ar": "المهام المقترحة:"},
    "plan_tache_ligne": {"fr": "  {numero}. {titre}{apres}", "en": "  {numero}. {titre}{apres}", "ar": "  {numero}. {titre}{apres}"},
    "plan_apres": {"fr": "  [apres {deps}]", "en": "  [after {deps}]", "ar": "  [بعد {deps}]"},
    "plan_critere": {"fr": "       critere : {critere}", "en": "       criterion: {critere}", "ar": "       المعيار: {critere}"},
    "plan_en_attente": {
        "fr": "Plan EN ATTENTE. Pour le creer : commander plan-accept {projet}",
        "en": "Plan PENDING. To create it: commander plan-accept {projet}",
        "ar": "الخطة في الانتظار. لإنشائها: commander plan-accept {projet}",
    },
    "taches_creees": {"fr": "{n} taches creees.", "en": "{n} tasks created.", "ar": "أُنشئت {n} مهمة."},
    "plan_refuse": {"fr": "Plan refuse.", "en": "Plan rejected.", "ar": "رُفضت الخطة."},

    # ---- producteurs et missions
    "producteur_declare": {
        "fr": "Producteur #{id} declare : {nom} ({type})",
        "en": "Producer #{id} declared: {nom} ({type})",
        "ar": "أُعلن المنتج #{id}: {nom} ({type})",
    },
    "autorisation_a_demander": {
        "fr": "Autorisation d'envoi a demander : {action}",
        "en": "Send authorization to request: {action}",
        "ar": "التصريح المطلوب للإرسال: {action}",
    },
    "producteur_ligne": {
        "fr": "#{id} {nom} [{type}] capacites : {capacites} | cout estime/appel : {cout}",
        "en": "#{id} {nom} [{type}] capabilities: {capacites} | estimated cost/call: {cout}",
        "ar": "#{id} {nom} [{type}] القدرات: {capacites} | التكلفة التقديرية/نداء: {cout}",
    },
    "producteur_aucune_capacite": {"fr": "-", "en": "-", "ar": "-"},
    "mission_creee": {
        "fr": "Mission #{id} creee (statut : {statut})",
        "en": "Mission #{id} created (status: {statut})",
        "ar": "أُنشئت البعثة #{id} (الحالة: {statut})",
    },
    "mission_ligne": {
        "fr": "#{id} tache #{tache} [{statut}] tentative {tentative}",
        "en": "#{id} task #{tache} [{statut}] attempt {tentative}",
        "ar": "#{id} المهمة #{tache} [{statut}] المحاولة {tentative}",
    },
    "livrable_recu": {
        "fr": "Livrable v{version} recu. Il n'est PAS verifie : lance « commander evaluate {mission} ».",
        "en": "Deliverable v{version} received. It is NOT verified: run « commander evaluate {mission} ».",
        "ar": "وصل المُخرَج v{version}. لم يتم التحقق منه: نفّذ « commander evaluate {mission} ».",
    },
    "livrable_titre": {"fr": "--- Livrable v{version} ---", "en": "--- Deliverable v{version} ---", "ar": "--- المُخرَج v{version} ---"},
    "correction_preparee": {
        "fr": "Correction preparee (tentative {tentative}). Relance : commander mission-run {mission}",
        "en": "Correction prepared (attempt {tentative}). Re-run: commander mission-run {mission}",
        "ar": "أُعِدّ التصحيح (المحاولة {tentative}). أعد التشغيل: commander mission-run {mission}",
    },

    # ---- couts
    "cout_inconnu": {
        "fr": "cout inconnu",
        "en": "cost unknown",
        "ar": "التكلفة غير معروفة",
    },
    "cout_inconnu_detail": {
        "fr": " (dont {n} appel(s) a cout inconnu)",
        "en": " (of which {n} call(s) with unknown cost)",
        "ar": " (منها {n} نداء بتكلفة غير معروفة)",
    },
    "cout_ligne": {
        "fr": "  {producteur} : {appels} appel(s), cout {cout} ({estimes} estime(s)), tokens {entree}/{sortie}",
        "en": "  {producteur}: {appels} call(s), cost {cout} ({estimes} estimated), tokens {entree}/{sortie}",
        "ar": "  {producteur}: {appels} نداء/نداءات، التكلفة {cout} ({estimes} تقديرية)، الرموز {entree}/{sortie}",
    },
    "cout_tokens_estimes": {
        "fr": " ({n} appel(s) aux tokens ESTIMES)",
        "en": " ({n} call(s) with ESTIMATED tokens)",
        "ar": " ({n} نداء/نداءات برموز تقديرية)",
    },

    # ---- autorisations, modes, grants, autopilot
    "autorisation_demandee": {
        "fr": "Autorisation #{id} demandee : {action} (en attente)",
        "en": "Authorization #{id} requested: {action} (pending)",
        "ar": "طُلب التصريح #{id}: {action} (قيد الانتظار)",
    },
    "autorisation_ligne": {
        "fr": "  #{id} [{decision}] {action}",
        "en": "  #{id} [{decision}] {action}",
        "ar": "  #{id} [{decision}] {action}",
    },
    "autorisation_decision": {
        "fr": "Autorisation #{id} : {decision}",
        "en": "Authorization #{id}: {decision}",
        "ar": "التصريح #{id}: {decision}",
    },
    "mode_defini": {
        "fr": "Mode du projet {projet} : {mode}",
        "en": "Project {projet} mode: {mode}",
        "ar": "وضع المشروع {projet}: {mode}",
    },
    "rappel_autopilot": {
        "fr": "Rappel : l'autopilot ne valide jamais ; il s'arrete des qu'une autorisation, le budget ou la limite de tentatives manque.",
        "en": "Reminder: autopilot never validates; it stops as soon as an authorization, the budget or the attempt limit is missing.",
        "ar": "تذكير: الطيار الآلي لا يتحقق أبداً؛ يتوقف بمجرد غياب تصريح أو ميزانية أو بلوغ حد المحاولات.",
    },
    "grant_cree": {
        "fr": "Autorisation permanente #{id} : {categorie} (max {max}). Effective seulement en mode autorise (actuel : {mode}).",
        "en": "Standing authorization #{id}: {categorie} (max {max}). Effective only in authorized mode (current: {mode}).",
        "ar": "تصريح دائم #{id}: {categorie} (الحد الأقصى {max}). فعّال فقط في الوضع المصرّح (الحالي: {mode}).",
    },
    "grant_illimite": {"fr": "illimite", "en": "unlimited", "ar": "غير محدود"},
    "grant_ligne": {
        "fr": "#{id} {categorie} | utilisations {uses}/{max}",
        "en": "#{id} {categorie} | uses {uses}/{max}",
        "ar": "#{id} {categorie} | الاستخدامات {uses}/{max}",
    },
    "aucune_grant": {
        "fr": "Aucune autorisation permanente active.",
        "en": "No active standing authorization.",
        "ar": "لا يوجد تصريح دائم نشط.",
    },
    "grant_revoque": {
        "fr": "Autorisation permanente revoquee.",
        "en": "Standing authorization revoked.",
        "ar": "أُلغي التصريح الدائم.",
    },
    "autopilot_resultat": {
        "fr": "Autopilot : {etat} - {raison}",
        "en": "Autopilot: {etat} - {raison}",
        "ar": "الطيار الآلي: {etat} - {raison}",
    },
    "autopilot_etape": {"fr": "  - {etape}", "en": "  - {etape}", "ar": "  - {etape}"},
    "autopilot_a_toi": {
        "fr": "A toi : commander deliverable {mission} puis commander validate {tache}",
        "en": "Your turn: commander deliverable {mission} then commander validate {tache}",
        "ar": "دورك: commander deliverable {mission} ثم commander validate {tache}",
    },

    # ---- memoire
    "memoire_creee": {
        "fr": "Memoire #{id} creee [{scope}/{fiabilite}]{expiration}",
        "en": "Memory #{id} created [{scope}/{fiabilite}]{expiration}",
        "ar": "أُنشئت الذاكرة #{id} [{scope}/{fiabilite}]{expiration}",
    },
    "memoire_maj": {
        "fr": "Memoire #{id} deja presente (mise a jour) [{scope}/{fiabilite}]{expiration}",
        "en": "Memory #{id} already present (updated) [{scope}/{fiabilite}]{expiration}",
        "ar": "الذاكرة #{id} موجودة مسبقاً (حُدِّثت) [{scope}/{fiabilite}]{expiration}",
    },
    "memoire_expire": {"fr": ", expire le {date}", "en": ", expires {date}", "ar": "، تنتهي في {date}"},
    "memoire_ligne": {
        "fr": "#{id} [{scope}/{fiabilite}] {contenu}{expiration}",
        "en": "#{id} [{scope}/{fiabilite}] {contenu}{expiration}",
        "ar": "#{id} [{scope}/{fiabilite}] {contenu}{expiration}",
    },
    "memoire_ligne_expire": {"fr": "  (expire {date})", "en": "  (expires {date})", "ar": "  (تنتهي {date})"},
    "memoire_vide": {"fr": "Memoire vide pour ce filtre.", "en": "No memory for this filter.", "ar": "الذاكرة فارغة لهذا الفلتر."},
    "memoire_detail": {
        "fr": "#{id} [{scope}] projet={projet} sujet={sujet} genre={genre}\n"
              "provenance : {provenance} | fiabilite : {fiabilite} | cree {cree} | maj {maj} | "
              "expire {expire} | archive {archive} | remplace #{remplace}\n\n{contenu}",
        "en": "#{id} [{scope}] project={projet} topic={sujet} kind={genre}\n"
              "source: {provenance} | reliability: {fiabilite} | created {cree} | updated {maj} | "
              "expires {expire} | archived {archive} | replaces #{remplace}\n\n{contenu}",
        "ar": "#{id} [{scope}] المشروع={projet} الموضوع={sujet} النوع={genre}\n"
              "المصدر: {provenance} | الموثوقية: {fiabilite} | أُنشئت {cree} | حُدِّثت {maj} | "
              "تنتهي {expire} | مؤرشفة {archive} | تستبدل #{remplace}\n\n{contenu}",
    },
    "memoire_jamais": {"fr": "jamais", "en": "never", "ar": "أبداً"},
    "rien_de_pertinent": {"fr": "Rien de pertinent.", "en": "Nothing relevant.", "ar": "لا شيء ذا صلة."},
    "memoire_recall_ligne": {
        "fr": "#{id} ({score}) [{scope}/{fiabilite}] {contenu}",
        "en": "#{id} ({score}) [{scope}/{fiabilite}] {contenu}",
        "ar": "#{id} ({score}) [{scope}/{fiabilite}] {contenu}",
    },
    "memoire_corrigee": {"fr": "Memoire #{id} corrigee.", "en": "Memory #{id} corrected.", "ar": "صُحِّحت الذاكرة #{id}."},
    "memoire_obsolete": {
        "fr": "Element marque comme depasse (conserve, non utilise).",
        "en": "Item marked as outdated (kept, not used).",
        "ar": "عُلِّم العنصر كمتجاوَز (محفوظ، غير مستخدم).",
    },
    "memoire_supprimee": {"fr": "Element supprime.", "en": "Item deleted.", "ar": "حُذف العنصر."},
    "memoire_purge": {
        "fr": "{supprimes} supprime(s), {archives} archive(s).",
        "en": "{supprimes} deleted, {archives} archived.",
        "ar": "{supprimes} محذوف، {archives} مؤرشف.",
    },
    "conflit": {
        "fr": "Conflit sur le sujet « {sujet} » : {items}",
        "en": "Conflict on topic « {sujet} »: {items}",
        "ar": "تعارض في الموضوع « {sujet} »: {items}",
    },
    "aucun_conflit": {
        "fr": "Aucune information contradictoire.",
        "en": "No conflicting information.",
        "ar": "لا توجد معلومات متعارضة.",
    },
    "context_corrige": {"fr": "Indice contextuel corrige.", "en": "Context hint corrected.", "ar": "صُحِّح المؤشر السياقي."},

    # ---- arret
    "arret_actif": {
        "fr": "ARRET D'URGENCE actif : plus aucune mission ni commande ne partira.",
        "en": "EMERGENCY STOP active: no mission or command will be sent.",
        "ar": "إيقاف الطوارئ مُفعّل: لن تُرسل أي بعثة أو أمر.",
    },
    "reprise": {"fr": "Reprise : arret d'urgence leve.", "en": "Resumed: emergency stop lifted.", "ar": "استُؤنف العمل: رُفع إيقاف الطوارئ."},

    # ---- chat
    "chat_entete": {
        "fr": "Conversation #{id} sur le projet {projet}. /confirm pour appliquer, /cancel pour jeter, /quit pour sortir.",
        "en": "Conversation #{id} on project {projet}. /confirm to apply, /cancel to discard, /quit to leave.",
        "ar": "المحادثة #{id} على المشروع {projet}. /confirm للتطبيق، /cancel للإلغاء، /quit للخروج.",
    },
    "chat_applique": {"fr": "Applique : {detail}", "en": "Applied: {detail}", "ar": "طُبِّق: {detail}"},
    "chat_jetee": {"fr": "Proposition jetee.", "en": "Proposal discarded.", "ar": "أُلغيت الاقتراحات."},
    "chat_vide": {"fr": "Conversation vide.", "en": "Empty conversation.", "ar": "محادثة فارغة."},
    "chat_attente": {
        "fr": "Proposition en attente : {resume} (commander chat-confirm {id})",
        "en": "Pending proposal: {resume} (commander chat-confirm {id})",
        "ar": "اقتراح قيد الانتظار: {resume} (commander chat-confirm {id})",
    },
    "chat_session_ligne": {
        "fr": "#{id}  langue {langue}  {cree} -> {maj}",
        "en": "#{id}  language {langue}  {cree} -> {maj}",
        "ar": "#{id}  اللغة {langue}  {cree} -> {maj}",
    },
    "chat_aucune_session": {"fr": "Aucune conversation.", "en": "No conversation.", "ar": "لا توجد محادثة."},
    "chat_note": {"fr": "Note : {texte}", "en": "Note: {texte}", "ar": "ملاحظة: {texte}"},
    "chat_proposition": {"fr": "Proposition en attente : {resume}", "en": "Pending proposal: {resume}", "ar": "اقتراح قيد الانتظار: {resume}"},
    "chat_proposition_aide": {
        "fr": "Pour l'appliquer : commander chat-confirm {id} (ou chat-cancel {id} pour la jeter)",
        "en": "To apply it: commander chat-confirm {id} (or chat-cancel {id} to discard it)",
        "ar": "لتطبيقه: commander chat-confirm {id} (أو chat-cancel {id} لإلغائه)",
    },
    "role_utilisateur": {"fr": "utilisateur", "en": "user", "ar": "المستخدم"},
    "role_assistant": {"fr": "assistant", "en": "assistant", "ar": "المساعد"},
    "role_systeme": {"fr": "systeme", "en": "system", "ar": "النظام"},
    "langue_inconnue": {"fr": "-", "en": "-", "ar": "-"},

    # ---- evaluation (etiquettes ; les observations stockees restent en francais)
    "eval_titre": {
        "fr": "Evaluation du livrable v{version} : {statut}",
        "en": "Deliverable v{version} evaluation: {statut}",
        "ar": "تقييم المُخرَج v{version}: {statut}",
    },
    "eval_jugement": {
        "fr": "A juger par l'utilisateur : {liste}",
        "en": "For the user to judge: {liste}",
        "ar": "للمستخدم الحكم: {liste}",
    },

    # ---- lecture web verifiee (les statuts stockes en base restent en francais)
    "recherche_bilan": {
        "fr": "Citations verifiees : {verifiees}/{total}{details}",
        "en": "Verified citations: {verifiees}/{total}{details}",
        "ar": "الاقتباسات المتحقَّق منها: {verifiees}/{total}{details}",
    },
    "recherche_detail_statut": {
        "fr": " ; {n} {statut}",
        "en": " ; {n} {statut}",
        "ar": " ؛ {n} {statut}",
    },
    "recherche_ligne": {
        "fr": "  {statut}  {url}",
        "en": "  {statut}  {url}",
        "ar": "  {statut}  {url}",
    },
    "recherche_detail": {
        "fr": " - {detail}",
        "en": " - {detail}",
        "ar": " - {detail}",
    },
    "recherche_statut_verifiee": {"fr": "verifiee", "en": "verified", "ar": "متحقَّق منها"},
    "recherche_statut_introuvable": {"fr": "introuvable", "en": "not found", "ar": "غير موجودة"},
    "recherche_statut_citation_trop_courte": {
        "fr": "citation trop courte", "en": "citation too short", "ar": "اقتباس قصير جدا"},
    "recherche_statut_texte_masque": {"fr": "texte masque", "en": "hidden text", "ar": "نص مخفي"},
    "recherche_statut_contenu_suspect": {
        "fr": "contenu suspect", "en": "suspicious content", "ar": "محتوى مشبوه"},
    "recherche_statut_source_inaccessible": {
        "fr": "source inaccessible", "en": "source unreachable", "ar": "المصدر غير متاح"},
    "recherche_statut_autre": {"fr": "autre", "en": "other", "ar": "أخرى"},

    # ---- bilan
    "bilan_titre": {"fr": "=== Bilan : {projet} ===", "en": "=== Report: {projet} ===", "ar": "=== الحصيلة: {projet} ==="},
    "bilan_etat": {"fr": "Etat : {etat}", "en": "State: {etat}", "ar": "الحالة: {etat}"},
    "bilan_taches": {
        "fr": "Taches : {valide} validee(s) | {a_valider} a valider | {en_cours} en cours | {bloque} bloquee(s) | {non_demarre} non demarree(s)",
        "en": "Tasks: {valide} validated | {a_valider} to validate | {en_cours} in progress | {bloque} blocked | {non_demarre} not started",
        "ar": "المهام: {valide} مُتحقَّق منها | {a_valider} في انتظار التحقق | {en_cours} جارية | {bloque} متوقفة | {non_demarre} لم تبدأ",
    },
    "bilan_budget": {
        "fr": "Budget : {budget} | depense : {depense} (couts estimes inclus)",
        "en": "Budget: {budget} | spent: {depense} (estimated costs included)",
        "ar": "الميزانية: {budget} | المصروف: {depense} (بما فيه التكاليف التقديرية)",
    },
    "bilan_impossible": {
        "fr": "Impossible dans les conditions actuelles :",
        "en": "Impossible under current conditions:",
        "ar": "غير ممكن في الظروف الحالية:",
    },
    "bilan_attention": {"fr": "Points d'attention :", "en": "Points of attention:", "ar": "نقاط تستدعي الانتباه:"},
    "bilan_prochaines": {"fr": "Prochaines actions :", "en": "Next actions:", "ar": "الإجراءات التالية:"},
    "bilan_aucune_action": {"fr": "  aucune", "en": "  none", "ar": "  لا شيء"},
    "bilan_tache_titre": {"fr": "\n#{id} {titre}  [{statut}]", "en": "\n#{id} {titre}  [{statut}]", "ar": "\n#{id} {titre}  [{statut}]"},
    "bilan_tache_detail": {
        "fr": "    demande : {demande} | envoye : {envoye} | retourne : {retourne}",
        "en": "    requested: {demande} | sent: {envoye} | returned: {retourne}",
        "ar": "    الطلب: {demande} | أُرسل: {envoye} | عاد: {retourne}",
    },
    "bilan_tache_controle": {
        "fr": "    controle automatique : {controle}",
        "en": "    automatic check: {controle}",
        "ar": "    التحقق الآلي: {controle}",
    },
    "bilan_tache_reste": {"fr": "    reste a faire : {reste}", "en": "    remaining: {reste}", "ar": "    المتبقي: {reste}"},
    "bilan_rappel": {
        "fr": "\nRappel : « controle » = criteres automatiques ; seule ta validation fait passer une tache a « validee ».",
        "en": "\nReminder: « check » = automatic criteria; only your validation moves a task to « validated ».",
        "ar": "\nتذكير: «التحقق» = معايير آلية؛ تحققك وحده ينقل المهمة إلى «مُتحقَّق منها».",
    },
    "etat_non_demarre": {"fr": "non demarre (aucune tache)", "en": "not started (no task)", "ar": "لم يبدأ (لا مهام)"},
    "etat_realise": {
        "fr": "realise (toutes les taches validees par l'utilisateur)",
        "en": "done (all tasks validated by the user)",
        "ar": "منجز (كل المهام تحقق منها المستخدم)",
    },
    "etat_impossible": {
        "fr": "impossible dans les conditions actuelles",
        "en": "impossible under current conditions",
        "ar": "غير ممكن في الظروف الحالية",
    },
    "etat_bloque": {"fr": "bloque", "en": "blocked", "ar": "متوقف"},
    "etat_a_valider": {"fr": "a valider par l'utilisateur", "en": "to be validated by the user", "ar": "في انتظار تحقق المستخدم"},
    "etat_en_cours": {"fr": "en cours", "en": "in progress", "ar": "جارٍ"},
    "reste_termine": {
        "fr": "termine (valide par l'utilisateur)",
        "en": "done (validated by the user)",
        "ar": "منتهٍ (تحقق منه المستخدم)",
    },
    "reste_annulee": {"fr": "annulee", "en": "cancelled", "ar": "ملغاة"},
    "reste_bloquee": {
        "fr": "BLOQUEE : decision requise (changer de producteur, revoir le brief ou les criteres)",
        "en": "BLOCKED: decision required (change producer, review the brief or the criteria)",
        "ar": "متوقفة: قرار مطلوب (تغيير المنتج، مراجعة الموجز أو المعايير)",
    },
    "reste_attend_prerequis": {
        "fr": "attend la validation des taches {manquants}",
        "en": "waiting for tasks {manquants} to be validated",
        "ar": "تنتظر التحقق من المهام {manquants}",
    },
    "reste_prete_a_lancer": {
        "fr": "prete a lancer : commander task-status {tache} prete",
        "en": "ready to start: commander task-status {tache} prete",
        "ar": "جاهزة للبدء: commander task-status {tache} prete",
    },
    "reste_creer_mission": {
        "fr": "creer une mission : commander mission-create {tache} <producteur>",
        "en": "create a mission: commander mission-create {tache} <producer>",
        "ar": "أنشئ بعثة: commander mission-create {tache} <producer>",
    },
    "reste_producteur_erreur": {
        "fr": "le producteur a echoue : relancer (commander mission-run {mission}) ou changer de producteur",
        "en": "the producer failed: re-run (commander mission-run {mission}) or change producer",
        "ar": "فشل المنتج: أعد التشغيل (commander mission-run {mission}) أو غيّر المنتج",
    },
    "reste_envoyer": {"fr": "envoyer : commander mission-run {mission}", "en": "send: commander mission-run {mission}", "ar": "أرسل: commander mission-run {mission}"},
    "reste_verifier": {"fr": "verifier : commander evaluate {mission}", "en": "check: commander evaluate {mission}", "ar": "تحقق: commander evaluate {mission}"},
    "reste_corriger": {
        "fr": "corriger : commander correct {mission} puis commander mission-run {mission}",
        "en": "correct: commander correct {mission} then commander mission-run {mission}",
        "ar": "صحّح: commander correct {mission} ثم commander mission-run {mission}",
    },
    "reste_valider": {
        "fr": "ta validation : lire le livrable (commander deliverable {mission}) puis commander validate {tache}{extra}",
        "en": "your validation: read the deliverable (commander deliverable {mission}) then commander validate {tache}{extra}",
        "ar": "تحققك: اقرأ المُخرَج (commander deliverable {mission}) ثم commander validate {tache}{extra}",
    },
    "reste_valider_extra": {
        "fr": " (a juger par toi : {liste})",
        "en": " (for you to judge: {liste})",
        "ar": " (لتحكم عليه: {liste})",
    },
    "reste_a_examiner": {"fr": "a examiner", "en": "to review", "ar": "للمراجعة"},
    "detail_non_demandee": {"fr": "non demandee", "en": "not requested", "ar": "غير مطلوبة"},
    "detail_jamais_envoye": {"fr": "jamais envoye", "en": "never sent", "ar": "لم تُرسل"},
    "detail_aucun_livrable": {"fr": "aucun livrable", "en": "no deliverable", "ar": "لا مُخرَج"},
    "detail_non_controle": {"fr": "non controle", "en": "not checked", "ar": "لم يُتحقق"},
    "detail_envois": {"fr": "{n} envoi(s)", "en": "{n} send(s)", "ar": "{n} إرسال"},
    "detail_livrables": {"fr": "{n} livrable(s)", "en": "{n} deliverable(s)", "ar": "{n} مُخرَج"},
    "detail_mission_producteur": {
        "fr": "mission #{mission} -> {producteur}",
        "en": "mission #{mission} -> {producteur}",
        "ar": "البعثة #{mission} -> {producteur}",
    },
    "blocage_arret": {
        "fr": "Arret d'urgence actif (commander resume pour reprendre)",
        "en": "Emergency stop active (commander resume to restart)",
        "ar": "إيقاف الطوارئ مُفعّل (commander resume للاستئناف)",
    },
    "blocage_plan": {
        "fr": "Un plan propose attend ta validation (plan-accept ou plan-reject)",
        "en": "A proposed plan awaits your validation (plan-accept or plan-reject)",
        "ar": "خطة مقترحة في انتظار موافقتك (plan-accept أو plan-reject)",
    },
    "blocage_autorisation": {
        "fr": "Autorisation en attente de ta decision : {action} (auth-decide {id})",
        "en": "Authorization awaiting your decision: {action} (auth-decide {id})",
        "ar": "تصريح في انتظار قرارك: {action} (auth-decide {id})",
    },
    "blocage_budget_80": {
        "fr": "Budget consomme a {pct} % ({depense} / {budget})",
        "en": "Budget used at {pct} % ({depense} / {budget})",
        "ar": "استُهلكت الميزانية بنسبة {pct} % ({depense} / {budget})",
    },
    "blocage_mission_erreur": {
        "fr": "Mission #{mission} en erreur chez le producteur (relance possible)",
        "en": "Mission #{mission} failed at the producer (re-run possible)",
        "ar": "البعثة #{mission} في خطأ عند المنتج (يمكن إعادة التشغيل)",
    },
    "blocage_aucun_producteur": {
        "fr": "Aucun producteur declare (commander producer-add)",
        "en": "No producer declared (commander producer-add)",
        "ar": "لا منتج مُعلن (commander producer-add)",
    },
    "impossible_budget": {
        "fr": "Budget epuise ({depense} / {budget}) alors qu'il reste des taches",
        "en": "Budget exhausted ({depense} / {budget}) while tasks remain",
        "ar": "الميزانية مستنفدة ({depense} / {budget}) وبقيت مهام",
    },
    "impossible_mission_bloquee": {
        "fr": "Mission #{mission} bloquee : {tentatives} tentatives sans resultat valide",
        "en": "Mission #{mission} blocked: {tentatives} attempts without a valid result",
        "ar": "البعثة #{mission} متوقفة: {tentatives} محاولات دون نتيجة صالحة",
    },
    "impossible_limite": {
        "fr": "Mission #{mission} : limite de {max} tentatives atteinte, correction impossible",
        "en": "Mission #{mission}: limit of {max} attempts reached, correction impossible",
        "ar": "البعثة #{mission}: بلغت حد {max} محاولات، التصحيح غير ممكن",
    },
    "impossible_prerequis": {
        "fr": "Tache #{tache} ne peut pas demarrer : prerequis {manquants} bloque(s) ou annule(s)",
        "en": "Task #{tache} cannot start: prerequisites {manquants} blocked or cancelled",
        "ar": "المهمة #{tache} لا تستطيع البدء: المتطلبات {manquants} متوقفة أو ملغاة",
    },

    # ---- ressources
    "ressources_aucun": {"fr": "Aucun producteur correspondant.", "en": "No matching producer.", "ar": "لا منتج مطابق."},
    "ressources_ligne": {
        "fr": "{nom} [{capacites}]\n"
              "    tentatives {tentatives} | reussites {reussites} | echecs {echecs} | "
              "cout total {cout} | cout par reussite {cps}\n"
              "    cout estime par appel {estime} (estimation) | niveau de preuve : {preuve}",
        "en": "{nom} [{capacites}]\n"
              "    attempts {tentatives} | successes {reussites} | failures {echecs} | "
              "total cost {cout} | cost per success {cps}\n"
              "    estimated cost per call {estime} (estimate) | evidence level: {preuve}",
        "ar": "{nom} [{capacites}]\n"
              "    المحاولات {tentatives} | النجاحات {reussites} | الإخفاقات {echecs} | "
              "التكلفة الإجمالية {cout} | التكلفة لكل نجاح {cps}\n"
              "    التكلفة التقديرية لكل نداء {estime} (تقدير) | مستوى الإثبات: {preuve}",
    },
    "ressources_aucune_capacite": {
        "fr": "aucune capacite declaree",
        "en": "no declared capability",
        "ar": "لا قدرات معلنة",
    },
    "preuve_inconnue": {"fr": "inconnue", "en": "unknown", "ar": "غير معروفة"},
    "preuve_faible": {"fr": "observee (echantillon faible)", "en": "observed (small sample)", "ar": "ملاحظة (عينة صغيرة)"},
    "preuve_observee": {"fr": "observee", "en": "observed", "ar": "ملاحظة"},

    # ---- catalogue de modeles (liste statique + prix reels)
    "modeles_instantane": {
        "fr": "Liste : instantane du {date} (source hermes-agent, MIT). Ni prix, ni taille de contexte, "
              "ni capacite : des identifiants, rien de plus.",
        "en": "List: snapshot from {date} (hermes-agent source, MIT). No prices, no context size, no "
              "capabilities: identifiers, nothing more.",
        "ar": "القائمة: نسخة بتاريخ {date} (المصدر hermes-agent، رخصة MIT). لا أسعار ولا حجم سياق ولا "
              "قدرات: معرّفات فقط.",
    },
    "modeles_entete": {
        "fr": "Fournisseurs : {fournisseurs} | modeles : {modeles}",
        "en": "Providers: {fournisseurs} | models: {modeles}",
        "ar": "المزودون: {fournisseurs} | النماذج: {modeles}",
    },
    "modeles_fournisseur": {
        "fr": "  {nom} ({n} modeles) | defaut : {defaut}",
        "en": "  {nom} ({n} models) | default: {defaut}",
        "ar": "  {nom} ({n} نموذجاً) | الافتراضي: {defaut}",
    },
    "modeles_ligne": {
        "fr": "    - {id}{marques}",
        "en": "    - {id}{marques}",
        "ar": "    - {id}{marques}",
    },
    "modeles_marque_defaut": {"fr": " (defaut)", "en": " (default)", "ar": " (افتراضي)"},
    "modeles_marque_choisi": {"fr": " (choisi)", "en": " (selected)", "ar": " (مختار)"},
    "modeles_marque_prix": {
        "fr": " [prix {entree} / {sortie} par million, {date}]",
        "en": " [price {entree} / {sortie} per million, {date}]",
        "ar": " [السعر {entree} / {sortie} لكل مليون، {date}]",
    },
    "modeles_marque_sans_prix": {"fr": " [prix inconnu]", "en": " [price unknown]", "ar": " [السعر غير معروف]"},
    "modeles_marque_outils": {"fr": " [outils]", "en": " [tools]", "ar": " [أدوات]"},
    "modeles_marque_gratuit": {"fr": " [gratuit]", "en": " [free]", "ar": " [مجاني]"},
    "modeles_prix_gratuit_ligne": {
        "fr": "  {modele} : gratuit (publie a 0 par le fournisseur){outils}",
        "en": "  {modele} : free (published at 0 by the provider){outils}",
        "ar": "  {modele} : مجاني (منشور بسعر 0 من المزوّد){outils}",
    },
    "modele_prix_gratuit": {
        "fr": "Prix : gratuit (le fournisseur publie ce modele a 0). Son cout est connu : 0.",
        "en": "Price: free (the provider publishes this model at 0). Its cost is known: 0.",
        "ar": "السعر: مجاني (ينشر المزوّد هذا النموذج بسعر 0). تكلفته معروفة: 0.",
    },
    "modeles_aucun_choisi": {
        "fr": "Aucun modele choisi : les prix de .env servent au calcul de cout.",
        "en": "No model selected: the .env prices are used for cost.",
        "ar": "لا نموذج مختار: أسعار .env تُستخدم في حساب التكلفة.",
    },
    "modele_choisi_ok": {
        "fr": "Modele choisi : {modele} ({fournisseur}).",
        "en": "Model selected: {modele} ({fournisseur}).",
        "ar": "النموذج المختار: {modele} ({fournisseur}).",
    },
    "modeles_rafraichis": {
        "fr": "Prix recuperes : {priced} modeles avec prix (dont {gratuits} gratuits), "
              "{sans_prix} sans prix, {hors} hors de l'instantane. Date : {date}.",
        "en": "Prices fetched: {priced} models with a price (of which {gratuits} free), "
              "{sans_prix} without, {hors} outside the snapshot. Date: {date}.",
        "ar": "الأسعار المُسترجعة: {priced} نموذجاً بسعر (منها {gratuits} مجاني)، {sans_prix} بلا سعر، "
              "{hors} خارج النسخة. التاريخ: {date}.",
    },
    "modeles_prix_resume": {
        "fr": "Prix en cache : {n} modeles, recuperes le {date} ({source}).",
        "en": "Cached prices: {n} models, fetched on {date} ({source}).",
        "ar": "الأسعار المخزنة: {n} نموذجاً، مُسترجعة في {date} ({source}).",
    },
    "modeles_prix_ligne": {
        "fr": "  {modele} : {entree} / {sortie} par million{outils}",
        "en": "  {modele} : {entree} / {sortie} per million{outils}",
        "ar": "  {modele} : {entree} / {sortie} لكل مليون{outils}",
    },
    "modeles_prix_vide": {
        "fr": "Aucun prix en cache : lance « commander modeles-rafraichir <projet> » "
              "(permission acceder_web).",
        "en": "No cached prices: run « commander modeles-rafraichir <project> » "
              "(acceder_web permission).",
        "ar": "لا أسعار مخزنة: نفّذ « commander modeles-rafraichir <projet> » (تصريح acceder_web).",
    },
    "modeles_prix_absent": {
        "fr": "Aucun prix en cache pour {modele}.",
        "en": "No cached price for {modele}.",
        "ar": "لا سعر مخزن للنموذج {modele}.",
    },
    "modeles_routage": {
        "fr": "Les appels partent chez OpenRouter avec cet identifiant (cle OPENROUTER_API_KEY). "
              "Sans choix, le fournisseur de .env (AI_COMMANDER_PROVIDER) reste la regle.",
        "en": "Calls go to OpenRouter with this identifier (OPENROUTER_API_KEY). With no selection, "
              "the .env provider (AI_COMMANDER_PROVIDER) remains the rule.",
        "ar": "تُوجَّه النداءات إلى OpenRouter بهذا المعرّف (OPENROUTER_API_KEY). بدون اختيار، "
              "يبقى مزوّد .env (AI_COMMANDER_PROVIDER) هو القاعدة.",
    },
    "modeles_filtre_outils": {
        "fr": "Filtre : seuls les modeles dont le support des outils est etabli par les prix en cache.",
        "en": "Filter: only models whose tool support is established by the cached prices.",
        "ar": "تصفية: فقط النماذج التي يؤكد دعمها للأدوات السعر المخزّن.",
    },
    "modele_portee_tache": {
        "fr": "choix de la tache",
        "en": "task selection",
        "ar": "اختيار المهمة",
    },
    "modele_portee_projet": {
        "fr": "choix du projet",
        "en": "project selection",
        "ar": "اختيار المشروع",
    },
    "modele_portee_choix": {
        "fr": "choix global",
        "en": "global selection",
        "ar": "الاختيار العام",
    },
    "modele_effectif_titre": {
        "fr": "Modele effectif ({portee}) : {modele}, fournisseur {fournisseur}.",
        "en": "Effective model ({portee}): {modele}, provider {fournisseur}.",
        "ar": "النموذج الفعلي ({portee}): {modele}، المزوّد {fournisseur}.",
    },
    "modele_effectif_aucun": {
        "fr": "Aucun modele du catalogue ne s'applique : fournisseur de .env ({fournisseur}), "
              "modele {modele}.",
        "en": "No catalog model applies: .env provider ({fournisseur}), model {modele}.",
        "ar": "لا نموذج من الكتالوج ينطبق: مزوّد .env ({fournisseur})، النموذج {modele}.",
    },
    "modele_prix_catalogue": {
        "fr": "Prix : {entree} / {sortie} par million de jetons (catalogue, recuperes le {date}).",
        "en": "Price: {entree} / {sortie} per million tokens (catalog, fetched on {date}).",
        "ar": "السعر: {entree} / {sortie} لكل مليون رمز (الكتالوج، مُسترجعة في {date}).",
    },
    "modele_prix_aucun": {
        "fr": "Prix : aucun prix en cache pour ce modele. Son cout est inconnu, et la regle du cout "
              "inconnu s'applique avant chaque appel (« commander modeles-rafraichir <projet> »).",
        "en": "Price: no cached price for this model. Its cost is unknown, and the unknown-cost rule "
              "applies before each call (« commander modeles-rafraichir <project> »).",
        "ar": "السعر: لا سعر مخزّن لهذا النموذج. تكلفته غير معروفة، وقاعدة التكلفة غير المعروفة "
              "تُطبَّق قبل كل نداء (« commander modeles-rafraichir <projet> »).",
    },
    "modele_outils_oui": {
        "fr": "Appels d'outils : supportes.",
        "en": "Tool calls: supported.",
        "ar": "نداءات الأدوات: مدعومة (السعر المخزّن).",
    },
    "modele_outils_non": {
        "fr": "Appels d'outils : non supportes. Ce modele ne doit pas servir la ou les outils sont "
              "necessaires (critere « outils »).",
        "en": "Tool calls: not supported. This model must not be used where tools are needed "
              "(« outils » criterion).",
        "ar": "نداءات الأدوات: غير مدعومة. لا يجوز استخدام هذا النموذج حيث تلزم الأدوات "
              "(معيار « outils »).",
    },
    "modele_outils_inconnu": {
        "fr": "Appels d'outils : inconnu (ni declare, ni dans les prix en cache). Recupere les prix "
              "(« commander modeles-rafraichir <projet> ») ou declare-le a l'enregistrement, avant "
              "de l'utiliser la ou les outils sont necessaires.",
        "en": "Tool calls: unknown (neither declared nor in the cached prices). Fetch the prices "
              "(« commander modeles-rafraichir <project> ») or declare it when registering, before "
              "using it where tools are needed.",
        "ar": "نداءات الأدوات: غير معروفة (لا سعر مخزّن). استرجع الأسعار قبل استخدامه حيث تلزم الأدوات.",
    },
    "modele_projet_ok": {
        "fr": "Modele du projet #{projet} : {modele} ({fournisseur}). Les taches sans choix propre "
              "l'utilisent ; une tache peut avoir le sien (« commander modele-tache »).",
        "en": "Project #{projet} model: {modele} ({fournisseur}). Tasks without their own selection "
              "use it; a task can have its own (« commander modele-tache »).",
        "ar": "نموذج المشروع #{projet}: {modele} ({fournisseur}). المهام بلا اختيار خاص تستخدمه؛ "
              "ويمكن لمهمة أن يكون لها اختيارها (« commander modele-tache »).",
    },
    "modele_tache_ok": {
        "fr": "Modele de la tache #{tache} : {modele} ({fournisseur}). Il l'emporte sur le projet.",
        "en": "Task #{tache} model: {modele} ({fournisseur}). It wins over the project.",
        "ar": "نموذج المهمة #{tache}: {modele} ({fournisseur}). له الأولوية على المشروع.",
    },
    "modele_retire_projet": {
        "fr": "Choix du projet #{projet} retire : il retombe sur le choix global, puis sur .env.",
        "en": "Project #{projet} selection removed: it falls back to the global selection, then .env.",
        "ar": "أُزيل اختيار المشروع #{projet}: يعود إلى الاختيار العام ثم إلى .env.",
    },
    "modele_retire_tache": {
        "fr": "Choix de la tache #{tache} retire : elle retombe sur le projet, puis sur le choix "
              "global, puis sur .env.",
        "en": "Task #{tache} selection removed: it falls back to the project, then the global "
              "selection, then .env.",
        "ar": "أُزيل اختيار المهمة #{tache}: تعود إلى المشروع ثم الاختيار العام ثم .env.",
    },
    "err_modele_manquant": {
        "fr": "Donne un identifiant de modele, ou --aucun pour retirer le choix.",
        "en": "Give a model identifier, or --aucun to remove the selection.",
        "ar": "أعطِ معرّف نموذج، أو --aucun لإزالة الاختيار.",
    },
    "err_modele_cible": {
        "fr": "Donne --projet <id> ou --tache <id>.",
        "en": "Give --projet <id> or --tache <id>.",
        "ar": "أعطِ --projet <id> أو --tache <id>.",
    },
    "err_fournisseur_sans_client": {
        "fr": "Fournisseur « {fournisseur} » : aucun client dans ce depot pour {modele}. Seul "
              "OpenRouter est branche ; choisis un identifiant servi par OpenRouter.",
        "en": "Provider « {fournisseur} »: no client in this repository for {modele}. Only "
              "OpenRouter is wired; pick an identifier served by OpenRouter.",
        "ar": "المزوّد « {fournisseur} »: لا عميل في هذا المستودع للنموذج {modele}. OpenRouter وحده "
              "موصول؛ اختر معرّفاً يخدمه OpenRouter.",
    },
    "err_modele_sans_outils": {
        "fr": "Le modele {modele} ne supporte pas les appels d'outils (prix en cache). Cette tache "
              "les exige : choisis un modele qui les supporte (« commander modeles --outils »).",
        "en": "Model {modele} does not support tool calls (cached prices). This task requires them: "
              "pick a model that supports them (« commander modeles --outils »).",
        "ar": "النموذج {modele} لا يدعم نداءات الأدوات (السعر المخزّن). هذه المهمة تتطلبها: اختر "
              "نموذجاً يدعمها (« commander modeles --outils »).",
    },
    "err_outils_inconnus": {
        "fr": "Support des appels d'outils inconnu pour {modele} : aucun prix en cache. Recupere-les "
              "(« commander modeles-rafraichir <projet> ») avant de l'utiliser sur une tache qui "
              "exige des outils.",
        "en": "Tool-call support unknown for {modele}: no cached price. Fetch them "
              "(« commander modeles-rafraichir <project> ») before using it on a task that needs tools.",
        "ar": "دعم نداءات الأدوات غير معروف للنموذج {modele}: لا سعر مخزّن. استرجعها "
              "(« commander modeles-rafraichir <projet> ») قبل استخدامه في مهمة تتطلب أدوات.",
    },
    "modele_ajoute": {
        "fr": "Modele enregistre a la main : {modele} ({fournisseur}). Il est selectionnable et "
              "appelable comme ceux de l'instantane.",
        "en": "Model registered by hand: {modele} ({fournisseur}). It can be selected and called "
              "like the snapshot ones.",
        "ar": "سُجِّل النموذج يدوياً: {modele} ({fournisseur}). يمكن اختياره واستدعاؤه كالنماذج الأخرى.",
    },
    "modele_retire": {
        "fr": "Modele enregistre retire : {modele}. Un choix qui le visait ne resout plus et sera "
              "refuse au lancement.",
        "en": "Registered model removed: {modele}. A selection pointing at it no longer resolves and "
              "will be refused at launch.",
        "ar": "أُزيل النموذج المسجَّل: {modele}. الاختيار الذي يشير إليه لن يُحلّ وسيُرفض عند الإطلاق.",
    },
    "modele_prix_enregistre": {
        "fr": "Prix : {entree} / {sortie} par million de jetons (declares a la main le {date}).",
        "en": "Price: {entree} / {sortie} per million tokens (declared by hand on {date}).",
        "ar": "السعر: {entree} / {sortie} لكل مليون رمز (مُعلَنة يدوياً في {date}).",
    },
    "modeles_enregistres_entete": {
        "fr": "  Enregistres a la main (hors instantane) :",
        "en": "  Registered by hand (outside the snapshot):",
        "ar": "  مسجَّلة يدوياً (خارج النسخة):",
    },
    "err_modele_deja_instantane": {
        "fr": "{modele} est deja dans l'instantane : il n'y a rien a enregistrer. Ses prix se "
              "recuperent avec « commander modeles-rafraichir <projet> ».",
        "en": "{modele} is already in the snapshot: nothing to register. Its prices come from "
              "« commander modeles-rafraichir <project> ».",
        "ar": "{modele} موجود في النسخة: لا شيء لتسجيله. تُسترجَع أسعاره بـ "
              "« commander modeles-rafraichir <projet> ».",
    },
    "err_gratuit_et_prix": {
        "fr": "--gratuit et des prix declares ne vont pas ensemble : un modele gratuit a des prix "
              "a 0, sans les saisir.",
        "en": "--gratuit and declared prices do not go together: a free model has prices of 0, "
              "without typing them.",
        "ar": "--gratuit والأسعار المُعلَنة لا يجتمعان: النموذج المجاني أسعاره 0، دون إدخالها.",
    },
    "err_prix_incomplet": {
        "fr": "Donne les deux prix (entree et sortie, par million de jetons), ou aucun des deux.",
        "en": "Give both prices (input and output, per million tokens), or neither.",
        "ar": "أعطِ السعرين (الإدخال والإخراج لكل مليون رمز)، أو لا شيء.",
    },
    "err_modele_absent": {
        "fr": "Aucun modele enregistre a la main sous le nom {modele}.",
        "en": "No model registered by hand under the name {modele}.",
        "ar": "لا نموذج مسجَّل يدوياً بهذا الاسم {modele}.",
    },
    "err_outils_contradictoires": {
        "fr": "Choisis --outils ou --sans-outils, pas les deux.",
        "en": "Choose --outils or --sans-outils, not both.",
        "ar": "اختر --outils أو --sans-outils، وليس الاثنين.",
    },
    "err_modele_inconnu": {
        "fr": "Modele inconnu : {modele}. Proches : {proches} (voir « commander modeles »).",
        "en": "Unknown model: {modele}. Close matches: {proches} (see « commander modeles »).",
        "ar": "نموذج غير معروف: {modele}. الأقرب: {proches} (انظر « commander modeles »).",
    },
    "err_catalogue": {
        "fr": "Catalogue de modeles illisible : {detail}",
        "en": "Model catalog unreadable: {detail}",
        "ar": "كتالوج النماذج غير قابل للقراءة: {detail}",
    },
    "err_prix_reponse": {
        "fr": "Reponse de prix inattendue : {detail}",
        "en": "Unexpected price response: {detail}",
        "ar": "استجابة أسعار غير متوقعة: {detail}",
    },
    "err_prix_aucun": {
        "fr": "Aucun prix exploitable dans la reponse : rien n'a ete enregistre ({detail}).",
        "en": "No usable price in the response: nothing was saved ({detail}).",
        "ar": "لا سعر صالح في الاستجابة: لم يُسجَّل شيء ({detail}).",
    },

    # ---- erreurs traduites (levees par le CORE ou le chat)
    "err_cout_inconnu_modele": {
        "fr": "Prix du modele {modele} non recupere : aucun appel facture ne demarre dessus. Recupere "
              "les prix (« commander modeles-rafraichir <projet> ») ou approuve explicitement cette "
              "action (« commander auth-decide {id} approve »), valable {heures} h.",
        "en": "Price of model {modele} not fetched: no billed call starts on it. Fetch the prices "
              "(« commander modeles-rafraichir <project> ») or approve this action explicitly "
              "(« commander auth-decide {id} approve »), valid {heures} h.",
        "ar": "سعر النموذج {modele} غير مُسترجَع: لا نداء مدفوع يبدأ عليه. استرجع الأسعار "
              "(« commander modeles-rafraichir <projet> ») أو وافق صراحة على هذا الإجراء "
              "(« commander auth-decide {id} approve »)، صالح {heures} ساعة.",
    },
    "err_cout_inconnu_avertissement": {
        "fr": "Prix non configures (AI_COMMANDER_PRICE_IN / AI_COMMANDER_PRICE_OUT a 0, et aucun prix en "
              "cache pour le modele choisi) : le cout de cette action est inconnu ({quoi}), donc rien ne "
              "demarre. Autorisation #{id} demandee : approuve-la avec « commander auth-decide {id} approve », "
              "ou renseigne les prix dans .env, ou lance « commander modeles-rafraichir <projet> » pour "
              "remplir la table depuis le fournisseur. Cet avertissement ne se repete pas, et l'approbation "
              "expire au bout de {heures} heures.",
        "en": "Prices not configured (AI_COMMANDER_PRICE_IN / AI_COMMANDER_PRICE_OUT are 0, and no cached "
              "price for the selected model): the cost of this action is unknown ({quoi}), so nothing "
              "starts. Authorization #{id} requested: approve it with "
              "« commander auth-decide {id} approve », or set the prices in .env, or run "
              "« commander modeles-rafraichir <project> » to fill the table from the provider. This warning "
              "does not repeat, and the approval expires after {heures} hours.",
        "ar": "الأسعار غير مضبوطة (AI_COMMANDER_PRICE_IN / AI_COMMANDER_PRICE_OUT تساوي 0، ولا سعر مخزن "
              "للنموذج المختار): تكلفة هذا الإجراء غير معروفة ({quoi})، لذلك لا يبدأ شيء. طُلب التصريح "
              "#{id}: وافق عليه بالأمر « commander auth-decide {id} approve »، أو اضبط الأسعار في .env، "
              "أو نفّذ « commander modeles-rafraichir <projet> » لملء الجدول من المزود. هذا التنبيه لا "
              "يتكرر، والتصريح ينتهي بعد {heures} ساعة.",
    },
    "err_cout_inconnu_bloque": {
        "fr": "Prix non configures : action bloquee jusqu'a l'approbation de l'autorisation #{id} "
              "(« commander auth-decide {id} approve »), ou jusqu'a ce que les prix soient renseignes "
              "dans .env ou lus chez le fournisseur (« commander modeles-rafraichir <projet> »).",
        "en": "Prices not configured: action blocked until authorization #{id} is approved "
              "(« commander auth-decide {id} approve »), or until the prices are set in .env or "
              "fetched from the provider (« commander modeles-rafraichir <project> »).",
        "ar": "الأسعار غير مضبوطة: الإجراء موقوف حتى الموافقة على التصريح #{id} "
              "(« commander auth-decide {id} approve »)، أو حتى ضبط الأسعار في .env أو استرجاعها من "
              "المزود (« commander modeles-rafraichir <projet> »).",
    },
    "err_cout_inconnu_refuse": {
        "fr": "Prix non configures : l'approbation « cout inconnu » a ete refusee pour ce projet, l'action "
              "reste bloquee. Renseigne AI_COMMANDER_PRICE_IN et AI_COMMANDER_PRICE_OUT dans .env, ou "
              "redemande l'autorisation (commander auth-request {projet} cout_inconnu).",
        "en": "Prices not configured: the « unknown cost » approval was refused for this project, the action "
              "stays blocked. Set AI_COMMANDER_PRICE_IN and AI_COMMANDER_PRICE_OUT in .env, or request the "
              "authorization again (commander auth-request {projet} cout_inconnu).",
        "ar": "الأسعار غير مضبوطة: رُفضت الموافقة على «التكلفة غير المعروفة» لهذا المشروع، ويبقى الإجراء موقوفاً. "
              "اضبط AI_COMMANDER_PRICE_IN و AI_COMMANDER_PRICE_OUT في .env، أو أعد طلب التصريح "
              "(commander auth-request {projet} cout_inconnu).",
    },
    "err_cout_inconnu_expire": {
        "fr": "L'approbation « cout inconnu » a expire ({heures} heures). Autorisation #{id} demandee : "
              "reapprouve-la avec « commander auth-decide {id} approve », ou renseigne les prix dans .env "
              "ou lance « commander modeles-rafraichir <projet> ».",
        "en": "The « unknown cost » approval has expired ({heures} hours). Authorization #{id} requested: "
              "approve it again with « commander auth-decide {id} approve », or set the prices in .env "
              "or run « commander modeles-rafraichir <project> ».",
        "ar": "انتهت الموافقة على «التكلفة غير المعروفة» ({heures} ساعة). طُلب التصريح #{id}: "
              "وافق عليه مجددا بالأمر « commander auth-decide {id} approve »، أو اضبط الأسعار في .env "
              "أو نفّذ « commander modeles-rafraichir <projet> ».",
    },
    "err_permission": {
        "fr": "Action non autorisee : {action} (demande-la avec « commander auth-request {projet} {action} »)",
        "en": "Action not authorized: {action} (request it with « commander auth-request {projet} {action} »)",
        "ar": "الإجراء غير مصرّح به: {action} (اطلبه بالأمر « commander auth-request {projet} {action} »)",
    },
    "err_arret": {
        "fr": "Arret d'urgence actif : lance « commander resume » pour reprendre",
        "en": "Emergency stop active: run « commander resume » to restart",
        "ar": "إيقاف الطوارئ مُفعّل: نفّذ « commander resume » للاستئناف",
    },
    "err_budget": {
        "fr": "Budget insuffisant : depense {depense} + cout estime {cout} > budget {budget}",
        "en": "Insufficient budget: spent {depense} + estimated cost {cout} > budget {budget}",
        "ar": "الميزانية غير كافية: المصروف {depense} + التكلفة التقديرية {cout} > الميزانية {budget}",
    },
    "err_dependance": {
        "fr": "Tache {tache} bloquee : prerequis non valides {manquants}",
        "en": "Task {tache} blocked: prerequisites {manquants} not validated",
        "ar": "المهمة {tache} متوقفة: المتطلبات {manquants} غير مُتحقَّق منها",
    },
    "err_tentatives": {
        "fr": "Limite de {max} tentatives atteinte pour la mission #{mission}",
        "en": "Limit of {max} attempts reached for mission #{mission}",
        "ar": "بلغت البعثة #{mission} حد {max} محاولات",
    },
    "err_autopilot_mode": {
        "fr": "Boucle automatique refusee : le projet est en mode « assiste ». Passe en mode autorise avec "
              "« commander mode-set {projet} autorise » et declare tes autorisations permanentes "
              "(« commander grant »).",
        "en": "Automatic loop refused: the project is in « assisted » mode. Switch to authorized mode with "
              "« commander mode-set {projet} autorise » and declare your standing authorizations "
              "(« commander grant »).",
        "ar": "رُفضت الحلقة الآلية: المشروع في الوضع «المساعد». انتقل إلى الوضع المصرّح بالأمر "
              "« commander mode-set {projet} autorise » وأعلن تصاريحك الدائمة (« commander grant »).",
    },
    "err_projet_introuvable": {
        "fr": "Projet {id} introuvable",
        "en": "Project {id} not found",
        "ar": "المشروع {id} غير موجود",
    },
    "err_tache_introuvable": {
        "fr": "Tache {id} introuvable",
        "en": "Task {id} not found",
        "ar": "المهمة {id} غير موجودة",
    },
    "err_mission_introuvable": {
        "fr": "Mission {id} introuvable",
        "en": "Mission {id} not found",
        "ar": "البعثة {id} غير موجودة",
    },
    "err_livrable_absent": {
        "fr": "Aucun livrable pour cette mission",
        "en": "No deliverable for this mission",
        "ar": "لا مُخرَج لهذه البعثة",
    },
    "err_mission_sans_livrable": {
        "fr": "La mission {id} n'a pas encore de livrable",
        "en": "Mission {id} has no deliverable yet",
        "ar": "البعثة {id} بلا مُخرَج بعد",
    },
    "err_aucune_evaluation": {
        "fr": "Aucune evaluation en echec : rien a corriger",
        "en": "No failed evaluation: nothing to correct",
        "ar": "لا تقييم فاشل: لا شيء لتصحيحه",
    },
    "err_plan_attente": {
        "fr": "Aucun plan en attente (lance d'abord « commander plan <projet> »)",
        "en": "No pending plan (run « commander plan <project> » first)",
        "ar": "لا خطة في الانتظار (نفّذ أولاً « commander plan <project> »)",
    },
    "err_chat_vide": {"fr": "Message vide", "en": "Empty message", "ar": "رسالة فارغة"},
    "err_chat_trop_long": {
        "fr": "Message trop long ({longueur} > {max} caracteres)",
        "en": "Message too long ({longueur} > {max} characters)",
        "ar": "الرسالة طويلة جداً ({longueur} > {max} حرفاً)",
    },
    "err_chat_conversation": {"fr": "Conversation {id} introuvable", "en": "Conversation {id} not found", "ar": "المحادثة {id} غير موجودة"},
    "err_chat_autre_projet": {
        "fr": "La conversation {id} appartient a un autre projet",
        "en": "Conversation {id} belongs to another project",
        "ar": "المحادثة {id} تنتمي إلى مشروع آخر",
    },
    "err_chat_proposition": {
        "fr": "Aucune proposition en attente pour cette conversation",
        "en": "No pending proposal for this conversation",
        "ar": "لا اقتراح قيد الانتظار لهذه المحادثة",
    },
    "err_chat_dependance": {
        "fr": "Dependance invalide : la tache {tache} n'existe pas dans ce projet",
        "en": "Invalid dependency: task {tache} does not exist in this project",
        "ar": "تبعية غير صالحة: المهمة {tache} غير موجودة في هذا المشروع",
    },
    "err_chat_tache": {"fr": "Tache {tache} introuvable dans ce projet", "en": "Task {tache} not found in this project", "ar": "المهمة {tache} غير موجودة في هذا المشروع"},
    "err_chat_moteur": {"fr": "Moteur de missions indisponible", "en": "Mission engine unavailable", "ar": "محرك البعثات غير متوفر"},
    "err_chat_action": {"fr": "Action inconnue : {action}", "en": "Unknown action: {action}", "ar": "إجراء غير معروف: {action}"},
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
