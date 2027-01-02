package com.aicommander.mobile

import android.app.Application
import com.aicommander.mobile.work.Notifications
import com.aicommander.mobile.work.Scheduler

class App : Application() {

    override fun onCreate() {
        super.onCreate()
        Notifications.creerCanal(this)
        Scheduler.synchroniser(this)
    }
}
