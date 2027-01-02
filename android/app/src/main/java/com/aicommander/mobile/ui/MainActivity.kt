package com.aicommander.mobile.ui

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.Menu
import android.view.MenuItem
import android.view.View
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import com.aicommander.mobile.R
import com.aicommander.mobile.data.Settings
import com.aicommander.mobile.databinding.ActivityMainBinding
import com.aicommander.mobile.model.InboxItem
import com.aicommander.mobile.net.ApiClient
import com.aicommander.mobile.net.ApiResult
import com.aicommander.mobile.work.Notifications
import kotlinx.coroutines.launch

/** La file de validation : la meme que sur le serveur, elle vient de l'API. */
class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private val adaptateur = InboxAdapter { item -> ouvrir(item) }
    private var enCours = false

    private val demandeNotifications =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        setSupportActionBar(binding.toolbar)
        binding.file.layoutManager = LinearLayoutManager(this)
        binding.file.adapter = adaptateur
        binding.rafraichir.setOnRefreshListener { charger() }
        binding.boutonReessayer.setOnClickListener { charger() }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !Notifications.autorise(this)) {
            demandeNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (!Settings(this).configure && savedInstanceState == null) {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
    }

    override fun onResume() {
        super.onResume()
        if (Settings(this).configure) {
            charger()
        } else {
            montrerConfigurationRequise()
        }
    }

    override fun onCreateOptionsMenu(menu: Menu): Boolean {
        menuInflater.inflate(R.menu.menu_main, menu)
        return true
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean = when (item.itemId) {
        R.id.action_rafraichir -> {
            charger()
            true
        }
        R.id.action_reglages -> {
            startActivity(Intent(this, SettingsActivity::class.java))
            true
        }
        else -> super.onOptionsItemSelected(item)
    }

    private fun charger() {
        val reglages = Settings(this)
        if (!reglages.configure) {
            startActivity(Intent(this, SettingsActivity::class.java))
            return
        }
        if (enCours) return
        enCours = true
        montrer(chargement = true)
        lifecycleScope.launch {
            when (val reponse = ApiClient(reglages.baseUrl, reglages.token).get("/inbox")) {
                is ApiResult.Ok -> {
                    val items = InboxItem.liste(reponse.valeur)
                    adaptateur.submitList(items)
                    Notifications.signaler(this@MainActivity, items.size)
                    sousTitre(items.size)
                    montrer(vide = items.isEmpty())
                }
                is ApiResult.Err -> montrer(erreur = reponse.message)
            }
            binding.rafraichir.isRefreshing = false
            enCours = false
        }
    }

    /** Premier lancement : on dit quoi faire au lieu de renvoyer l'ecran de reglages en boucle. */
    private fun montrerConfigurationRequise() {
        adaptateur.submitList(emptyList())
        sousTitre(0)
        binding.chargement.visibility = View.GONE
        binding.file.visibility = View.GONE
        binding.erreur.visibility = View.GONE
        binding.vide.visibility = View.VISIBLE
        binding.titreVide.text = "Serveur non configuré"
        binding.texteVide.text =
            "Renseigne l'adresse du serveur et le jeton dans Réglages (menu en haut à droite)."
    }

    private fun sousTitre(total: Int) {
        supportActionBar?.subtitle = when (total) {
            0 -> getString(R.string.rien_a_valider)
            1 -> "1 tâche à valider"
            else -> "$total tâches à valider"
        }
    }

    private fun montrer(chargement: Boolean = false, vide: Boolean = false, erreur: String? = null) {
        binding.chargement.visibility = if (chargement) View.VISIBLE else View.GONE
        binding.file.visibility = if (!chargement && !vide && erreur == null) View.VISIBLE else View.GONE
        binding.vide.visibility = if (vide) View.VISIBLE else View.GONE
        binding.erreur.visibility = if (erreur != null) View.VISIBLE else View.GONE
        binding.texteErreur.text = erreur.orEmpty()
        if (vide) {
            binding.titreVide.text = getString(R.string.rien_a_valider)
            binding.texteVide.text = getString(R.string.rien_a_valider_aide)
        }
    }

    private fun ouvrir(item: InboxItem) {
        startActivity(
            Intent(this, DetailActivity::class.java)
                .putExtra(DetailActivity.EXTRA_ITEM, item.brut)
        )
    }
}
