package com.aicommander.mobile.work

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.aicommander.mobile.data.Settings
import com.aicommander.mobile.net.ApiClient
import com.aicommander.mobile.net.ApiResult

/** Verification en arriere-plan de la file, sans Firebase ni compte Google. */
class InboxWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val reglages = Settings(applicationContext)
        if (!reglages.configure) return Result.success()
        return when (val reponse = ApiClient(reglages.baseUrl, reglages.token).get("/inbox")) {
            is ApiResult.Ok -> {
                Notifications.signaler(applicationContext, reponse.valeur.optInt("total", 0))
                Result.success()
            }
            // Jeton refuse : reessayer ne changerait rien, l'utilisateur doit le remplacer.
            is ApiResult.Err -> if (reponse.statut == 401 || reponse.statut == 403) {
                Result.success()
            } else {
                Result.retry()
            }
        }
    }
}
