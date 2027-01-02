package com.aicommander.mobile

import com.aicommander.mobile.data.JetonChiffre
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Le jeton stocke doit etre illisible sans la cle, et une valeur abimee doit lever. */
class JetonChiffreTest {

    private fun cle(): SecretKey {
        val generateur = KeyGenerator.getInstance("AES")
        generateur.init(256)
        return generateur.generateKey()
    }

    @Test
    fun aller_retour() {
        val k = cle()
        val jeton = "jeton-secret-de-test-0123456789"
        val chiffre = JetonChiffre.chiffrer(jeton, k)
        assertEquals(jeton, JetonChiffre.dechiffrer(chiffre, k))
    }

    @Test
    fun le_clair_n_apparait_pas_dans_le_stocke() {
        val chiffre = JetonChiffre.chiffrer("jeton-secret-de-test", cle())
        assertTrue(chiffre.startsWith("v1:"))
        assertNotEquals("jeton-secret-de-test", chiffre)
        assertTrue(!chiffre.contains("jeton-secret"))
    }

    @Test
    fun deux_ecritures_du_meme_jeton_different() {
        val k = cle()
        assertNotEquals(JetonChiffre.chiffrer("abc", k), JetonChiffre.chiffrer("abc", k))
    }

    @Test
    fun une_autre_cle_ne_dechiffre_pas() {
        val chiffre = JetonChiffre.chiffrer("abc", cle())
        assertThrows(Exception::class.java) { JetonChiffre.dechiffrer(chiffre, cle()) }
    }

    @Test
    fun une_valeur_abimee_leve() {
        val k = cle()
        val chiffre = JetonChiffre.chiffrer("abc", k)
        val abime = chiffre.dropLast(4) + "AAAA"
        assertThrows(Exception::class.java) { JetonChiffre.dechiffrer(abime, k) }
        assertThrows(Exception::class.java) { JetonChiffre.dechiffrer("n'importe quoi", k) }
    }
}
