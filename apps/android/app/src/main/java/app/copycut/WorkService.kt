package app.copycut

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.ServiceCompat

/**
 * Keeps the app in the foreground while a Reel is made or drawn. The work itself runs in the view
 * models; this only tells Android the app is busy, so leaving the app for a minute does not
 * freeze or close it in the middle of a Reel (a made Reel takes minutes on the phone).
 */
class WorkService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "Making a Reel", NotificationManager.IMPORTANCE_LOW))
        val notice = Notification.Builder(this, CHANNEL)
            .setContentTitle("CopyCut is working on your Reel")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .build()
        // always, also for a stop: a service started as foreground must show itself before it may end.
        // The platform call, not ServiceCompat: this core library drops the media type and Android 15 then refuses.
        when {
            Build.VERSION.SDK_INT >= 35 -> startForeground(1, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROCESSING)
            Build.VERSION.SDK_INT >= 29 -> startForeground(1, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else -> startForeground(1, notice)
        }
        if (intent?.action == STOP) {
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
        return START_NOT_STICKY
    }

    // Android 15 ends a long-running service of these types after some hours: end quietly, the work goes on
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    companion object {
        private const val CHANNEL = "work"
        private const val STOP = "app.copycut.STOP_WORK"
        private var asked = false

        /** Called when work starts or ends. Never fails the work: without the service it just runs unprotected. */
        fun set(context: Context, working: Boolean) {
            if (working == asked) return
            asked = working
            val intent = Intent(context, WorkService::class.java).apply { if (!working) action = STOP }
            runCatching { context.startForegroundService(intent) }
        }
    }
}
