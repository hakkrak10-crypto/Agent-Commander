package com.aicommander.mobile.ui

import android.view.LayoutInflater
import android.view.ViewGroup
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.aicommander.mobile.databinding.ItemInboxBinding
import com.aicommander.mobile.model.InboxItem

class InboxAdapter(private val clic: (InboxItem) -> Unit) :
    ListAdapter<InboxItem, InboxAdapter.Vue>(DIFF) {

    class Vue(val binding: ItemInboxBinding) : RecyclerView.ViewHolder(binding.root)

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Vue =
        Vue(ItemInboxBinding.inflate(LayoutInflater.from(parent.context), parent, false))

    override fun onBindViewHolder(holder: Vue, position: Int) {
        val item = getItem(position)
        with(holder.binding) {
            projet.text = item.projetNom
            titre.text = "#" + item.tacheId + " " + item.titre
            val livrable = item.livrable
            meta.text = if (livrable == null) {
                "Aucun livrable"
            } else {
                "Livrable v" + livrable.version + " · " + livrable.mots + " mots · mission #" +
                    (item.missionId ?: 0)
            }
            resume.text = "Contrôles : " + item.resume.ok + " réussi(s), " + item.resume.echec +
                " en échec, " + item.resume.nonVerifiable + " non vérifiable(s), " +
                item.resume.aJuger + " à juger"
            etat.text = if (item.preteAValider) {
                "Prête à valider"
            } else {
                item.raisonBlocage ?: "En attente"
            }
            root.setOnClickListener { clic(item) }
        }
    }

    private companion object {
        val DIFF = object : DiffUtil.ItemCallback<InboxItem>() {
            override fun areItemsTheSame(a: InboxItem, b: InboxItem): Boolean = a.tacheId == b.tacheId
            override fun areContentsTheSame(a: InboxItem, b: InboxItem): Boolean =
                a.cle == b.cle && a.titre == b.titre && a.preteAValider == b.preteAValider
        }
    }
}
