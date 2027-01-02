package com.aicommander.mobile.model

import org.json.JSONArray
import org.json.JSONObject

/* ---------- petits lecteurs JSON surs (null explicite, jamais "null") ---------- */

fun JSONObject.texte(cle: String): String? =
    if (isNull(cle)) null else optString(cle).takeIf { it.isNotBlank() }

fun JSONObject.entier(cle: String): Int? = if (isNull(cle)) null else optInt(cle)

/* ---------- objets du serveur ---------- */

data class Resume(val ok: Int, val echec: Int, val nonVerifiable: Int, val aJuger: Int) {
    val total: Int get() = ok + echec + nonVerifiable + aJuger
    companion object {
        fun from(o: JSONObject?): Resume = if (o == null) Resume(0, 0, 0, 0) else Resume(
            ok = o.optInt("ok"),
            echec = o.optInt("echec"),
            nonVerifiable = o.optInt("non_verifiable"),
            aJuger = o.optInt("a_juger")
        )
    }
}

data class Manque(val critere: String, val type: String, val observation: String?) {
    val libelleType: String
        get() = when (type) {
            "echec" -> "Echec"
            "non_verifiable" -> "Non verifiable"
            else -> "A juger"
        }
    companion object {
        fun liste(a: JSONArray?): List<Manque> {
            if (a == null) return emptyList()
            val out = ArrayList<Manque>(a.length())
            for (i in 0 until a.length()) {
                val o = a.optJSONObject(i) ?: continue
                out.add(
                    Manque(
                        critere = o.optString("critere", "critere"),
                        type = o.optString("type", "a_juger"),
                        observation = o.texte("observation")
                    )
                )
            }
            return out
        }
    }
}

data class Livrable(
    val id: Int,
    val version: Int,
    val mots: Int,
    val succesAnnonce: Boolean,
    val creeLe: String?,
    val contenu: String
) {
    companion object {
        fun from(o: JSONObject?): Livrable? {
            if (o == null) return null
            return Livrable(
                id = o.optInt("id"),
                version = o.optInt("version"),
                mots = o.optInt("mots"),
                succesAnnonce = o.optBoolean("succes_annonce"),
                creeLe = o.texte("cree_le"),
                contenu = if (o.isNull("contenu")) "" else o.optString("contenu")
            )
        }
    }
}

data class Evaluation(
    val id: Int,
    val statut: String,
    val controles: String,
    val manques: List<Manque>,
    val resume: Resume,
    val coherence: String?,
    val jugementHumain: List<String>
) {
    companion object {
        fun from(o: JSONObject?): Evaluation? {
            if (o == null) return null
            val rapport = o.optJSONObject("rapport")
            return Evaluation(
                id = o.optInt("id"),
                statut = o.optString("statut"),
                controles = rendreControles(rapport),
                manques = Manque.liste(o.optJSONArray("manques")),
                resume = Resume.from(o.optJSONObject("resume_controles")),
                coherence = rapport?.texte("coherence"),
                jugementHumain = listeTextes(rapport?.optJSONArray("jugement_humain"))
            )
        }

        fun listeTextes(a: JSONArray?): List<String> {
            if (a == null) return emptyList()
            val out = ArrayList<String>(a.length())
            for (i in 0 until a.length()) out.add(a.optString(i))
            return out
        }

        private fun rendreControles(rapport: JSONObject?): String {
            val controles = rapport?.optJSONArray("controles") ?: return ""
            val sb = StringBuilder()
            for (i in 0 until controles.length()) {
                val c = controles.optJSONObject(i) ?: continue
                sb.append("- ").append(c.optString("critere", "critere"))
                    .append(" : ").append(libelleResultat(c.optString("resultat")))
                val observation = c.texte("observation")
                if (observation != null) sb.append("\n  ").append(observation)
                sb.append('\n')
            }
            return sb.toString().trim()
        }

        private fun libelleResultat(resultat: String): String = when (resultat) {
            "ok" -> "reussi"
            "echec" -> "en echec"
            "non_verifiable" -> "non verifiable"
            else -> resultat
        }
    }
}

data class InboxItem(
    val projetId: Int,
    val projetNom: String,
    val tacheId: Int,
    val titre: String,
    val statut: String,
    val criteres: String,
    val missionId: Int?,
    val producteurId: Int?,
    val tentative: Int?,
    val livrable: Livrable?,
    val evaluation: Evaluation?,
    val coherence: String?,
    val jugementHumain: List<String>,
    val manques: List<Manque>,
    val resume: Resume,
    val preteAValider: Boolean,
    val raisonBlocage: String?
) {
    val cle: String get() = "$tacheId-${livrable?.id ?: 0}-${evaluation?.id ?: 0}"

    fun enJson(): String = JSONObject().put("brut", true).toString()

    companion object {
        fun liste(racine: JSONObject): List<InboxItem> {
            val file = racine.optJSONArray("file") ?: return emptyList()
            val out = ArrayList<InboxItem>(file.length())
            for (i in 0 until file.length()) {
                val o = file.optJSONObject(i) ?: continue
                out.add(depuis(o))
            }
            return out
        }

        fun depuis(o: JSONObject): InboxItem {
            val projet = o.optJSONObject("projet")
            val tache = o.optJSONObject("tache")
            val mission = o.optJSONObject("mission")
            val evaluation = Evaluation.from(o.optJSONObject("evaluation"))
            val jugement = listeTextes(o.optJSONArray("jugement_humain"))
            return InboxItem(
                projetId = projet?.optInt("id") ?: 0,
                projetNom = projet?.optString("nom").orEmpty(),
                tacheId = tache?.optInt("id") ?: 0,
                titre = tache?.optString("titre").orEmpty(),
                statut = tache?.optString("statut").orEmpty(),
                criteres = tache?.optString("criteres").orEmpty(),
                missionId = mission?.entier("id"),
                producteurId = mission?.entier("producteur_id"),
                tentative = mission?.entier("tentative"),
                livrable = Livrable.from(o.optJSONObject("livrable")),
                evaluation = evaluation,
                coherence = o.texte("coherence") ?: evaluation?.coherence,
                jugementHumain = if (jugement.isEmpty()) evaluation?.jugementHumain ?: emptyList() else jugement,
                manques = Manque.liste(o.optJSONArray("manques")),
                resume = Resume.from(o.optJSONObject("resume_controles")),
                preteAValider = o.optBoolean("prete_a_valider"),
                raisonBlocage = o.texte("raison_blocage")
            )
        }

        fun listeTextes(a: JSONArray?): List<String> {
            if (a == null) return emptyList()
            val out = ArrayList<String>(a.length())
            for (i in 0 until a.length()) out.add(a.optString(i))
            return out
        }
    }
}
