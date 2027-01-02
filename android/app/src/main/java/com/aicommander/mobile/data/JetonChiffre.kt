package com.aicommander.mobile.data

import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Enveloppe du jeton : AES/GCM, avec une IV tiree au hasard a chaque ecriture.
 *
 * Format stocke : « v1: » suivi de base64(iv || chiffre || etiquette). La cle
 * ne vit pas ici : elle vient du magasin de cles Android (voir CleJeton), ou
 * d'une cle generee dans les tests. Sans la cle, le contenu des preferences ne
 * dit rien : c'est tout l'interet.
 */
object JetonChiffre {

    private const val TRANSFORMATION = "AES/GCM/NoPadding"
    private const val TAILLE_IV = 12
    private const val TAILLE_ETIQUETTE = 128
    private const val PREFIXE = "v1:"

    fun chiffrer(clair: String, cle: SecretKey): String {
        val iv = ByteArray(TAILLE_IV).also { SecureRandom().nextBytes(it) }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, cle, GCMParameterSpec(TAILLE_ETIQUETTE, iv))
        val chiffre = cipher.doFinal(clair.toByteArray(Charsets.UTF_8))
        return PREFIXE + Base64.getEncoder().encodeToString(iv + chiffre)
    }

    fun dechiffrer(blob: String, cle: SecretKey): String {
        require(blob.startsWith(PREFIXE)) { "format de jeton inconnu" }
        val octets = Base64.getDecoder().decode(blob.removePrefix(PREFIXE))
        require(octets.size > TAILLE_IV) { "jeton tronque" }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(
            Cipher.DECRYPT_MODE, cle,
            GCMParameterSpec(TAILLE_ETIQUETTE, octets.copyOfRange(0, TAILLE_IV))
        )
        return String(cipher.doFinal(octets.copyOfRange(TAILLE_IV, octets.size)), Charsets.UTF_8)
    }
}
