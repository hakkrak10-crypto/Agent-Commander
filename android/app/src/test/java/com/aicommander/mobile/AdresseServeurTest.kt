package com.aicommander.mobile

import com.aicommander.mobile.data.AdresseServeur
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Regle de transport : https partout, http en clair seulement vers une adresse
 * locale ou privee. C'est la regle qui protege le jeton hors du reseau de la
 * maison.
 */
class AdresseServeurTest {

    @Test
    fun https_est_toujours_accepte() {
        assertNull(AdresseServeur.refus("https://commander.example.com"))
        assertNull(AdresseServeur.refus("https://commander.example.com:8443"))
        assertNull(AdresseServeur.refus("https://192.168.1.10"))
        assertNull(AdresseServeur.refus("https://8.8.8.8"))
    }

    @Test
    fun http_local_ou_prive_est_accepte() {
        val acceptees = listOf(
            "http://127.0.0.1:8765",
            "http://localhost:8765",
            "http://10.0.0.5",
            "http://10.255.255.254",
            "http://172.16.3.4",
            "http://172.31.255.254",
            "http://192.168.1.20",
            "http://[::1]:8765"
        )
        for (adresse in acceptees) {
            assertNull(adresse, AdresseServeur.refus(adresse))
        }
    }

    @Test
    fun http_public_est_refuse() {
        val refusees = listOf(
            "http://commander.example.com",
            "http://8.8.8.8",
            "http://172.15.0.1",
            "http://172.32.0.1",
            "http://192.169.1.1",
            "http://11.0.0.1"
        )
        for (adresse in refusees) {
            assertNotNull(adresse, AdresseServeur.refus(adresse))
        }
    }

    @Test
    fun le_refus_dit_quoi_faire() {
        val message = AdresseServeur.refus("http://commander.example.com")
        assertNotNull(message)
        assertTrue(message!!.contains("https"))
    }

    @Test
    fun adresses_illisibles_refusees() {
        assertNotNull(AdresseServeur.refus(""))
        assertNotNull(AdresseServeur.refus("ftp://commander.example.com"))
        assertNotNull(AdresseServeur.refus("pas une adresse"))
    }

    @Test
    fun normalisation() {
        assertEquals("https://commander.example.com", AdresseServeur.normaliser(" commander.example.com/ "))
        assertEquals("http://127.0.0.1:8765", AdresseServeur.normaliser("http://127.0.0.1:8765/"))
        assertEquals("", AdresseServeur.normaliser("   "))
        assertFalse(AdresseServeur.privee("commander.example.com"))
        assertTrue(AdresseServeur.privee("192.168.0.1"))
    }
}
