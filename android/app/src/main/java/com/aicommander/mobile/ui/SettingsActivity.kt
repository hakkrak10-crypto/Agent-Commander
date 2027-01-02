package com.aicommander.mobile.ui

import android.os.Bundle
import android.view.MenuItem
import android.view.View
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.aicommander.mobile.data.Settings
import com.aicommander.mobile.databinding.ActivitySettingsBinding
import com.aicommander.mobile.net.ApiClient
import com.aicommander.mobile.net.ApiResult
import com.aicommander.mobile.work.Scheduler
import kotlinx.coroutines.launch

/** Adresse du serveur et jeton. Le jeton n'est jamais reaffiche ailleurs. */
class SettingsActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySettingsBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivitySettingsBinding.inflate(layoutInflater)
        setContentView(binding.root)
        setSupportActionBar(binding.toolbar)
        supportActionBar?.setDisplayHomeAsUpEnabled(true)

        val reglages = Settings(this)
        binding.adresse.setText(reglages.baseUrl)
        binding.jeton.setText(reglages.token)
        binding.boutonTester.setOnClickListener { tester() }
        binding.boutonEnregistrer.setOnClickListener { enregistrer() }
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        if (item.itemId == android.R.id.home) {
            finish()
            return true
        }
        return super.onOptionsItemSelected(item)
    }

    private fun adresse(): String = Settings.normalize(binding.adresse.text.toString())

    private fun jeton(): String = binding.jeton.text.toString().trim()

    private fun tester() {
        val url = adresse()
        val cle = jeton()
        if (url.isEmpty() || cle.isEmpty()) {
            afficher("Renseigne l'adresse et le jeton.", erreur = true)
            return
        }
        afficher("Test en cours...", erreur = false)
        lifecycleScope.launch {
            when (val reponse = ApiClient(url, cle).get("/health")) {
                is ApiResult.Ok -> {
                    val version = reponse.valeur.optString("version", "?")
                    val arret = reponse.valeur.optBoolean("arret_urgence", false)
                    val etat = if (arret) "Arret d'urgence actif." else "Arret d'urgence inactif."
                    afficher("Connecte. Version $version. $etat", erreur = false)
                }
                is ApiResult.Err -> afficher(reponse.message, erreur = true)
            }
        }
    }

    private fun enregistrer() {
        val url = adresse()
        val cle = jeton()
        if (url.isEmpty()) {
            afficher("L'adresse du serveur est vide.", erreur = true)
            return
        }
        if (cle.isEmpty()) {
            afficher("Le jeton est vide.", erreur = true)
            return
        }
        if (Settings.enClair(url)) {
            AlertDialog.Builder(this)
                .setTitle("Connexion non chiffree")
                .setMessage(
                    "Cette adresse est en http : le jeton et les livrables circulent en clair " +
                        "sur le reseau. A n'utiliser que sur un reseau de confiance, jamais " +
                        "depuis l'exterieur. Continue ?"
                )
                .setNegativeButton("Annuler", null)
                .setPositiveButton("Enregistrer quand meme") { _, _ -> sauver(url, cle) }
                .show()
            return
        }
        sauver(url, cle)
    }

    private fun sauver(url: String, cle: String) {
        val reglages = Settings(this)
        reglages.baseUrl = url
        reglages.token = cle
        reglages.dernierTotalNotifie = 0
        Scheduler.synchroniser(this)
        afficher("Enregistre.", erreur = false)
        finish()
    }

    private fun afficher(message: String, erreur: Boolean) {
        binding.resultat.visibility = View.VISIBLE
        binding.resultat.text = message
        binding.resultat.setTextColor(
            getColor(if (erreur) com.aicommander.mobile.R.color.rouge else com.aicommander.mobile.R.color.bleu_accent)
        )
    }
}
