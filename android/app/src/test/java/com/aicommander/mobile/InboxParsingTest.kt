package com.aicommander.mobile

import com.aicommander.mobile.model.InboxItem
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class InboxParsingTest {

    private val exemple = """
    {"file":[{"projet":{"id":1,"nom":"Refonte"},
    "tache":{"id":7,"titre":"Ecrire la note","criteres":"3 pages","statut":"a_verifier","prerequis":[]},
    "mission":{"id":3,"projet_id":1,"tache_id":7,"producteur_id":2,"statut":"terminee","tentative":1,"cree_le":"2027-01-02T04:00:00"},
    "livrable":{"id":12,"mission_id":3,"version":2,"succes_annonce":true,"cree_le":"2027-01-02T04:10:00","mots":120,"contenu":"Note complete."},
    "evaluation":{"id":7,"livrable_id":12,"statut":"terminee",
      "rapport":{"controles":[{"critere":"format","type":"auto","resultat":"ok","observation":"conforme"},
        {"critere":"sources","type":"auto","resultat":"echec","observation":"aucune source"}],
        "coherence":"Annonce de succes coherente.","jugement_humain":["ton"]},
      "manques":[{"critere":"sources","type":"echec","observation":"aucune source"}],
      "resume_controles":{"ok":1,"echec":1,"non_verifiable":0,"a_juger":1}},
    "coherence":"Annonce de succes coherente.","jugement_humain":["ton"],
    "prete_a_valider":false,"raison_blocage":null,
    "manques":[{"critere":"sources","type":"echec","observation":"aucune source"}],
    "resume_controles":{"ok":1,"echec":1,"non_verifiable":0,"a_juger":1}}],
    "total":1}
    """.trimIndent()

    @Test
    fun file_lue_en_entier() {
        val items = InboxItem.liste(JSONObject(exemple))
        assertEquals(1, items.size)
        val item = items[0]
        assertEquals(7, item.tacheId)
        assertEquals("Refonte", item.projetNom)
        assertEquals("Ecrire la note", item.titre)
        assertEquals(3, item.missionId)
        assertEquals(12, item.livrable?.id)
        assertEquals("Note complete.", item.livrable?.contenu)
        assertEquals(7, item.evaluation?.id)
        assertEquals(1, item.manques.size)
        assertEquals("sources", item.manques[0].critere)
        assertEquals(1, item.resume.echec)
        assertEquals(1, item.resume.aJuger)
        assertEquals("Annonce de succes coherente.", item.coherence)
        assertEquals(listOf("ton"), item.jugementHumain)
        assertFalse(item.preteAValider)
        assertNull(item.raisonBlocage)
    }

    @Test
    fun controle_rendu_lisible() {
        val item = InboxItem.liste(JSONObject(exemple))[0]
        val controles = item.evaluation?.controles.orEmpty()
        assertTrue(controles.contains("sources"))
        assertTrue(controles.contains("en echec"))
    }

    @Test
    fun file_vide() {
        assertTrue(InboxItem.liste(JSONObject("""{"file":[],"total":0}""")).isEmpty())
    }

    @Test
    fun livrable_sans_contenu_ne_casse_pas() {
        val sans = JSONObject("""{"file":[{"projet":{"id":1,"nom":"P"},"tache":{"id":2,"titre":"T"},"livrable":null,"evaluation":null,"manques":[],"prete_a_valider":false,"raison_blocage":"aucun livrable recu"}],"total":1}""")
        val item = InboxItem.liste(sans)[0]
        assertNull(item.livrable)
        assertNull(item.evaluation)
        assertEquals("aucun livrable recu", item.raisonBlocage)
        assertEquals(0, item.resume.total)
    }
}
