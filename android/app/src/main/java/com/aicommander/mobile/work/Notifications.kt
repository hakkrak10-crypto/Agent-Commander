package com.aicommander.mobile.work

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.aicommander.mobile.ui.MainActivity
import com.aicommander.mobile.R
import com.aicommander.mobile.data.Settings

/**
 * Une seule notification, remplacee a chaque changement de total : pas d'empilement.
 * Aucune donnee du livrable ne sort dans la notification.
 */
object Notifications {

    const val CANAL = "a_valider"
    private const val ID = 1001

    fun creerCanal(context: Context) {
        val canal = NotificationChannel(
            CANAL, "Tâches à valider", NotificationManager.IMPORTANCE_DEFAULT
        ).apply { description = "Une tâche attend ta décision sur AI Commander." }
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(canal)
    }

    fun autorise(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
        return ContextCompat.checkSelfPermission(
            context, Manifest.permission.POST_NOTIFICATIONS
        ) == PackageManager.PERMISSION_GRANTED
    }

    /** Previent une seule fois par total : une verification toutes les 15 min ne doit pas spammer. */
    fun signaler(context: Context, total: Int) {
        val reglages = Settings(context)
        if (total <= 0) {
            reglages.dernierTotalNotifie = 0
            return
        }
        if (total == reglages.dernierTotalNotifie) return
        if (!autorise(context)) return
        val intention = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val attente = PendingIntent.getActivity(
            context, 0, intention,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val titre = if (total == 1) {
            "Une tâche attend ta décision"
        } else {
            "$total tâches attendent ta décision"
        }
        val notification = NotificationCompat.Builder(context, CANAL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(titre)
            .setContentText("Ouvre AI Commander pour lire le livrable et ses manques.")
            .setContentIntent(attente)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(ID, notification)
            reglages.dernierTotalNotifie = total
        } catch (_: SecurityException) {
            // permission retiree entre-temps : rien a faire
        }
    }
}
