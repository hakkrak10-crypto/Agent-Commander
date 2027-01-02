package com.aicommander.mobile.work

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.aicommander.mobile.data.Settings
import java.util.concurrent.TimeUnit

object Scheduler {

    private const val NOM = "verification_file_a_valider"

    /** Quinze minutes : le minimum qu'Android autorise pour un travail periodique. */
    fun synchroniser(context: Context) {
        val gestionnaire = WorkManager.getInstance(context)
        if (!Settings(context).configure) {
            gestionnaire.cancelUniqueWork(NOM)
            return
        }
        val contraintes = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val demande = PeriodicWorkRequestBuilder<InboxWorker>(15, TimeUnit.MINUTES)
            .setConstraints(contraintes)
            .build()
        gestionnaire.enqueueUniquePeriodicWork(NOM, ExistingPeriodicWorkPolicy.UPDATE, demande)
    }
}
