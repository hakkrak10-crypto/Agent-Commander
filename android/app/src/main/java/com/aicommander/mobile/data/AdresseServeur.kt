package com.aicommander.mobile.data

import java.net.URI

/**
 * Adresse du serveur : normalisation et regle de transport.
 *
 * Le https est la seule option pour une adresse publique. Le http en clair
 * n'est accepte que pour une adresse locale ou privee : 127.0.0.1, localhost,
 * ::1, 10.x, 172.16 a 172.31, 192.168.x. C'est le seul cas ou le jeton peut
 * circuler en clair sans quitter le reseau de la maison.
 */
object AdresseServeur {

    /** Accepte « commander.example.com » et garde « https://commander.example.com ». */
    fun normaliser(brut: String): String {
        var valeur = brut.trim()
        if (valeur.isEmpty()) return ""
        if (!valeur.startsWith("http://") && !valeur.startsWith("https://")) {
            valeur = "https://$valeur"
        }
        return valeur.trimEnd('/')
    }

    /** null si l'adresse est acceptable, sinon la raison du refus, en francais. */
    fun refus(adresse: String): String? {
        val uri = try {
            URI(adresse.trim())
        } catch (e: Exception) {
            return "Adresse illisible."
        }
        val schema = uri.scheme?.lowercase() ?: return "Adresse sans http:// ni https://."
        if (schema != "http" && schema != "https") {
            return "Seuls http:// et https:// sont acceptes."
        }
        val hote = uri.host?.lowercase()?.trim('[', ']') ?: return "Adresse sans nom d'hote."
        if (schema == "https") return null
        if (privee(hote)) return null
        return "En http, seules les adresses locales ou privees sont acceptees " +
            "(127.0.0.1, localhost, 10.x, 172.16 a 172.31, 192.168.x). " +
            "Utilise https pour $hote."
    }

    /** Vrai pour une adresse locale ou privee, seule tolerance du http en clair. */
    fun privee(hote: String): Boolean {
        if (hote == "localhost" || hote == "::1" || hote == "0.0.0.0") return true
        val parties = hote.split('.')
        if (parties.size != 4) return false
        val octets = parties.map { morceau ->
            morceau.toIntOrNull()?.takeIf { nombre -> nombre in 0..255 } ?: return false
        }
        return when {
            octets[0] == 127 -> true
            octets[0] == 10 -> true
            octets[0] == 192 && octets[1] == 168 -> true
            octets[0] == 172 && octets[1] in 16..31 -> true
            else -> false
        }
    }
}
