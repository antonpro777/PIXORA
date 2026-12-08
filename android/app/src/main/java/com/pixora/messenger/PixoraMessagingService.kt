package com.pixora.messenger

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Person
import android.content.Intent
import android.media.RingtoneManager
import android.os.Build
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class PixoraMessagingService : FirebaseMessagingService() {
    companion object {
        const val CALL_CHANNEL_ID = "incoming_calls_v2"
    }

    override fun onNewToken(token: String) {
        getSharedPreferences("pixora_push", MODE_PRIVATE)
            .edit().putString("fcm_token", token).apply()
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val data = message.data
        if (data["type"] != "incoming_call") return
        val callId = data["call_id"] ?: return
        val mode = data["mode"] ?: "audio"
        val callerName = data["caller_name"] ?: "Входящий звонок"
        showIncomingCall(callId, mode, callerName)
    }

    private fun callIntent(callId: String, action: String, mode: String, callerName: String): PendingIntent {
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra("call_id", callId)
            putExtra("call_action", action)
            putExtra("call_mode", mode)
            putExtra("caller_name", callerName)
        }
        return PendingIntent.getActivity(
            this, (callId + action).hashCode(), intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    private fun showIncomingCall(callId: String, mode: String, callerName: String) {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            manager.getNotificationChannel(CALL_CHANNEL_ID) == null
        ) {
            val channel = NotificationChannel(
                CALL_CHANNEL_ID, "Входящие звонки", NotificationManager.IMPORTANCE_HIGH
            ).apply {
                setSound(
                    RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE),
                    android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 450, 250, 450, 250, 700)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }
            manager.createNotificationChannel(channel)
        }

        val answer = callIntent(callId, "accept", mode, callerName)
        val decline = callIntent(callId, "decline", mode, callerName)
        val fullScreen = callIntent(callId, "ring", mode, callerName)
        val title = if (mode == "video") "Входящий видеозвонок" else "Входящий аудиозвонок"

        // Android 7.x does not have notification channels; use the legacy builder there.
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CALL_CHANNEL_ID)
        } else {
            Notification.Builder(this)
        }
            .setSmallIcon(android.R.drawable.sym_call_incoming)
            .setContentTitle(callerName)
            .setContentText(title)
            .setCategory(Notification.CATEGORY_CALL)
            .setPriority(Notification.PRIORITY_MAX)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setAutoCancel(false)
            .setTimeoutAfter(90_000)
            .setFullScreenIntent(fullScreen, true)
            .setContentIntent(fullScreen)
            .addAction(Notification.Action.Builder(
                android.graphics.drawable.Icon.createWithResource(this, android.R.drawable.sym_call_missed),
                "Отклонить", decline
            ).build())
            .addAction(Notification.Action.Builder(
                android.graphics.drawable.Icon.createWithResource(this, android.R.drawable.sym_action_call),
                "Ответить", answer
            ).build())

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            builder.setTimeoutAfter(90_000)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val person = Person.Builder().setName(callerName).setImportant(true).build()
            builder.setStyle(Notification.CallStyle.forIncomingCall(person, decline, answer))
        }
        manager.notify(callId.hashCode(), builder.build())
    }
}
