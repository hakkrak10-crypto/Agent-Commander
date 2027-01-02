package com.aicommander.mobile.data

import android.content.Context

/**
 * Adresse du serveur et jeton Bearer. Rien d'autre n'est stocke, et le jeton
 * n'est jamais ecrit dans le journal ni affiche.
 *
 * Le jeton est chiffre (AES/GCM, cle dans le magasin de cles Android) avant
 * d'entrer dans les SharedPreferences : une preference lisible sur un
 * telephone derobe, ou dans une sauvegarde, ne contient plus le jeton en
 * clair. Un jeton ecrit par une version anterieure est converti a la premiere
 * lecture, puis l'ancienne valeur en clair est effacee.
 */
class Settings(context: Context) {

    private val prefs = context.applicationContext
        .getSharedPreferences("ai_commander", Context.MODE_PRIVATE)

    var baseUrl: String
        get() = prefs.getString(KEY_URL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_URL, normaliser(value)).apply()
        }

    var token: String
        get() = jetonEnClair()
        set(value) {
            val propre = value.trim()
            val editeur = prefs.edit()
            if (propre.isEmpty()) {
                editeur.remove(KEY_TOKEN_CHIFFRE)
            } else {
                // Si le magasin de cles refuse, on n'ecrit rien : jamais de repli
                // en clair, et pas de plantage de l'ecran de reglages.
                val chiffre = try {
                    JetonChiffre.chiffrer(propre, CleJeton.obtenir())
                } catch (e: Exception) {
                    null
                }
                if (chiffre == null) {
                    editeur.remove(KEY_TOKEN_CHIFFRE)
                } else {
                    editeur.putString(KEY_TOKEN_CHIFFRE, chiffre)
                }
            }
            editeur.remove(KEY_TOKEN_ANCIEN).apply()
        }

    var dernierTotalNotifie: Int
        get() = prefs.getInt(KEY_LAST_NOTIFIED, 0)
        set(value) {
            prefs.edit().putInt(KEY_LAST_NOTIFIED, value).apply()
        }

    val configure: Boolean
        get() = baseUrl.isNotEmpty() && token.isNotEmpty()

    fun oublierJeton() {
        prefs.edit().remove(KEY_TOKEN_CHIFFRE).remove(KEY_TOKEN_ANCIEN).apply()
    }

    private fun jetonEnClair(): String {
        val chiffre = prefs.getString(KEY_TOKEN_CHIFFRE, null)
        if (chiffre != null) {
            return try {
                JetonChiffre.dechiffrer(chiffre, CleJeton.obtenir())
            } catch (e: Exception) {
                // cle perdue (reinstallation, restauration) ou valeur abimee :
                // on repart proprement, l'ecran de reglages redemandera le jeton.
                oublierJeton()
                ""
            }
        }
        val ancien = prefs.getString(KEY_TOKEN_ANCIEN, null) ?: return ""
        token = ancien      // migration : on rechiffre, puis on efface le clair
        return ancien
    }

    companion object {
        private const val KEY_URL = "base_url"
        private const val KEY_TOKEN_CHIFFRE = "jeton_chiffre"
        private const val KEY_TOKEN_ANCIEN = "jeton"
        private const val KEY_LAST_NOTIFIED = "dernier_total_notifie"

        /** Accepte « commander.example.com » et garde « https://commander.example.com ». */
        fun normaliser(raw: String): String = AdresseServeur.normaliser(raw)

        /** null si l'adresse est acceptable, sinon la raison du refus. */
        fun refus(url: String): String? = AdresseServeur.refus(url)
    }
}
