package com.aicommander.mobile.data

import android.content.Context

/**
 * Adresse du serveur et jeton Bearer. Rien d'autre n'est stocke, et le jeton
 * n'est jamais ecrit dans le journal ni affiche.
 */
class Settings(context: Context) {

    private val prefs = context.applicationContext
        .getSharedPreferences("ai_commander", Context.MODE_PRIVATE)

    var baseUrl: String
        get() = prefs.getString(KEY_URL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_URL, normalize(value)).apply()
        }

    var token: String
        get() = prefs.getString(KEY_TOKEN, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_TOKEN, value.trim()).apply()
        }

    var dernierTotalNotifie: Int
        get() = prefs.getInt(KEY_LAST_NOTIFIED, 0)
        set(value) {
            prefs.edit().putInt(KEY_LAST_NOTIFIED, value).apply()
        }

    val configure: Boolean
        get() = baseUrl.isNotEmpty() && token.isNotEmpty()

    fun oublierJeton() {
        prefs.edit().remove(KEY_TOKEN).apply()
    }

    companion object {
        private const val KEY_URL = "base_url"
        private const val KEY_TOKEN = "jeton"
        private const val KEY_LAST_NOTIFIED = "dernier_total_notifie"

        /** Accepte « commander.example.com » et garde « https://commander.example.com ». */
        fun normalize(raw: String): String {
            var value = raw.trim()
            if (value.isEmpty()) return ""
            if (!value.startsWith("http://") && !value.startsWith("https://")) {
                value = "https://$value"
            }
            return value.trimEnd('/')
        }

        fun enClair(url: String): Boolean = url.startsWith("http://")
    }
}
