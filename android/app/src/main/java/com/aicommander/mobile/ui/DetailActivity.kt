package com.aicommander.mobile.ui

import android.os.Bundle
import android.view.MenuItem
import android.view.View
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.aicommander.mobile.R
import com.aicommander.mobile.data.Settings
import com.aicommander.mobile.databinding.ActivityDetailBinding
import com.aicommander.mobile.model.InboxItem
import com.aicommander.mobile.net.ApiClient
import com.aicommander.mobile.net.ApiResult
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Le livrable complet, ses manques, et la seule action de l'app : valider.
 * Rien ici ne peut desserrer une regle du serveur.
 */
class DetailActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_ITEM = "item"
    }

    private lateinit var binding: ActivityDetailBinding
    private lateinit var item: InboxItem
    private var envoi = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityDetailBinding.inflate(layoutInflater)
        setContentView(binding.root)
        setSupportActionBar(binding.toolbar)
        supportActionBar?.setDisplayHomeAsUpEnabled(true)

        val brut = intent.getStringExtra(EXTRA_ITEM)
        val lu = brut?.let { runCatching { InboxItem.depuis(JSONObject(it)) }.getOrNull() }
        if (lu == null) {
            finish()
            return
        }
        item = lu
        remplir()
        binding.caseLue.setOnCheckedChangeListener { _, _ -> majBouton() }
        binding.boutonValider.setOnClickListener { confirmer() }
        binding.boutonRecharger.setOnClickListener {
            setResult(RESULT_OK)
            finish()
        }
        majBouton()
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        if (item.itemId == android.R.id.home) {
            finish()
            return true
        }
        return super.onOptionsItemSelected(item)
    }

    private fun remplir() {
        binding.projet.text = item.projetNom
        binding.titre.text = "#" + item.tacheId + " " + item.titre

        val morceaux = mutableListOf<String>()
        item.missionId?.let { morceaux.add("Mission #$it") }
        val livrable = item.livrable
        if (livrable == null) {
            morceaux.add("aucun livrable")
        } else {
            morceaux.add("livrable v" + livrable.version + " · " + livrable.mots + " mots")
            livrable.creeLe?.let { morceaux.add(jolieDate(it)) }
        }
        item.producteurId?.let { morceaux.add("producteur #$it") }
        binding.meta.text = morceaux.joinToString(" · ")

        binding.criteres.text = item.criteres.ifBlank { "Aucun critere d'acceptation formule." }
        binding.livrable.text = livrable?.contenu?.takeIf { it.isNotBlank() } ?: "Aucun livrable recu."

        remplirManques()
        remplirJugement()

        val resume = item.resume
        binding.resumeControles.text = "Controles : " + resume.ok + " reussi(s), " +
            resume.echec + " en echec, " + resume.nonVerifiable + " non verifiable(s), " +
            resume.aJuger + " a juger."

        val coherence = item.coherence
        if (coherence.isNullOrBlank()) {
            binding.coherence.visibility = View.GONE
        } else {
            binding.coherence.visibility = View.VISIBLE
            binding.coherence.text = coherence
        }

        if (item.preteAValider) {
            binding.blocValidation.visibility = View.VISIBLE
        } else {
            binding.blocValidation.visibility = View.GONE
            binding.blocBlocage.visibility = View.VISIBLE
            binding.texteBlocage.text = "Validation impossible : " +
                (item.raisonBlocage ?: "condition non remplie") + "."
        }
    }

    private fun remplirManques() {
        binding.manques.removeAllViews()
        if (item.manques.isEmpty()) {
            binding.manquesVide.visibility = View.VISIBLE
            binding.manquesVide.text = if (item.evaluation == null) {
                item.raisonBlocage ?: "Pas encore d'evaluation."
            } else {
                "Aucun ecart automatique. Les criteres laisses a ton jugement restent ta decision."
            }
            return
        }
        binding.manquesVide.visibility = View.GONE
        for (manque in item.manques) {
            val vue = TextView(this)
            vue.text = buildString {
                append("• ").append(manque.libelleType).append(" — ").append(manque.critere)
                manque.observation?.let { append("\n   ").append(it) }
            }
            vue.setTextColor(ContextCompat.getColor(this, couleurManque(manque.type)))
            vue.textSize = 14f
            vue.setPadding(0, 8, 0, 8)
            binding.manques.addView(vue)
        }
    }

    private fun remplirJugement() {
        binding.jugement.removeAllViews()
        if (item.jugementHumain.isEmpty()) {
            binding.jugementVide.visibility = View.VISIBLE
            return
        }
        binding.jugementVide.visibility = View.GONE
        for (critere in item.jugementHumain) {
            val vue = TextView(this)
            vue.text = "• $critere"
            vue.textSize = 14f
            vue.setPadding(0, 6, 0, 6)
            binding.jugement.addView(vue)
        }
    }

    private fun couleurManque(type: String): Int = when (type) {
        "echec" -> R.color.rouge
        "non_verifiable" -> R.color.orange
        else -> R.color.bleu_accent
    }

    private fun majBouton() {
        binding.boutonValider.isEnabled =
            item.preteAValider && binding.caseLue.isChecked && !envoi
    }

    private fun confirmer() {
        val livrable = item.livrable ?: return
        val resume = item.resume
        val message = "Valider « " + item.titre + " » ?\n\n" +
            "Livrable v" + livrable.version + " · controles : " + resume.ok + " reussi(s), " +
            resume.echec + " en echec, " + item.manques.size + " point(s) a juger.\n\n" +
            "La validation est definitive et debloque les taches suivantes."
        AlertDialog.Builder(this)
            .setTitle("Validation definitive")
            .setMessage(message)
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Valider") { _, _ -> valider() }
            .show()
    }

    private fun valider() {
        val livrable = item.livrable ?: return
        val evaluation = item.evaluation ?: return
        val reglages = Settings(this)
        if (!reglages.configure) {
            finish()
            return
        }
        envoi = true
        majBouton()
        binding.etatValidation.visibility = View.GONE
        binding.boutonRecharger.visibility = View.GONE
        lifecycleScope.launch {
            val corps = JSONObject()
                .put("confirme", true)
                .put("livrable_id", livrable.id)
                .put("evaluation_id", evaluation.id)
            val chemin = "/tasks/" + item.tacheId + "/validate"
            when (val reponse = ApiClient(reglages.baseUrl, reglages.token).post(chemin, corps)) {
                is ApiResult.Ok -> {
                    Toast.makeText(
                        this@DetailActivity,
                        "Tache #" + item.tacheId + " validee.",
                        Toast.LENGTH_LONG
                    ).show()
                    setResult(RESULT_OK)
                    finish()
                }
                is ApiResult.Err -> {
                    binding.etatValidation.visibility = View.VISIBLE
                    binding.etatValidation.text = reponse.message
                    if (reponse.statut == 409) {
                        // Le livrable ou l'evaluation a change : on ne valide pas ce qu'on n'a pas lu.
                        binding.caseLue.isChecked = false
                        binding.boutonRecharger.visibility = View.VISIBLE
                    }
                    envoi = false
                    majBouton()
                }
            }
        }
    }

    private fun jolieDate(iso: String): String =
        iso.replace("T", " ").take(16)
}
