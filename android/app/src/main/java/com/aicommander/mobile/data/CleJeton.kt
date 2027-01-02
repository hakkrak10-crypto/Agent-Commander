package com.aicommander.mobile.data

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyStore
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey

/**
 * La cle qui protege le jeton vit dans le magasin de cles Android
 * (AndroidKeyStore), jamais dans les SharedPreferences : elle ne sort pas du
 * telephone, n'est pas lisible par une sauvegarde, et le materiel peut la
 * garder hors de portee du systeme de fichiers.
 */
object CleJeton {

    private const val ALIAS = "ai_commander_jeton"
    private const val MAGASIN = "AndroidKeyStore"

    fun obtenir(): SecretKey {
        val magasin = KeyStore.getInstance(MAGASIN).apply { load(null) }
        val existante = magasin.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry
        if (existante != null) return existante.secretKey

        val generateur = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, MAGASIN)
        generateur.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generateur.generateKey()
    }

    /** A appeler seulement si l'on veut rendre les jetons stockes illisibles. */
    fun oublier() {
        val magasin = KeyStore.getInstance(MAGASIN).apply { load(null) }
        if (magasin.containsAlias(ALIAS)) magasin.deleteEntry(ALIAS)
    }
}
