package com.pixora.messenger

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Person
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.RingtoneManager
import android.os.Build
import java.net.HttpURLConnection
import java.net.URL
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
        when (data["type"]) {
            "incoming_call" -> {
                val callId = data["call_id"] ?: return
                val mode = data["mode"] ?: "audio"
                val callerName = data["caller_name"] ?: "Входящий звонок"
                showIncomingCall(callId, mode, callerName, data["caller_avatar_url"])
            }
            "incoming_message" -> {
                val senderId = data["sender_id"] ?: return
                val senderName = data["sender_name"] ?: "Новое сообщение"
                showIncomingMessage(senderId, senderName, data["body"] ?: "Вам пришло новое сообщение", data["sender_avatar_url"])
            }
        }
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

    private fun loadAvatar(url: String?): Bitmap? {
        if (url.isNullOrBlank() || !url.startsWith("https://")) return null
        var connection: HttpURLConnection? = null
        return try {
            connection = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 2500
                readTimeout = 2500
                instanceFollowRedirects = true
            }
            connection.inputStream.use { BitmapFactory.decodeStream(it) }
        } catch (_: Exception) {
            null
        } finally {
            connection?.disconnect()
        }
    }

    private fun showIncomingMessage(senderId: String, senderName: String, body: String, avatarUrl: String?) {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && manager.getNotificationChannel("pixora_messages") == null) {
            manager.createNotificationChannel(NotificationChannel("pixora_messages", "Сообщения", NotificationManager.IMPORTANCE_HIGH))
        }
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra("open_chat_user_id", senderId)
        }
        val pending = PendingIntent.getActivity(this, ("message:" + senderId).hashCode(), intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val avatar = loadAvatar(avatarUrl)
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(this, "pixora_messages") else Notification.Builder(this)
        builder.setSmallIcon(android.R.drawable.sym_action_chat)
            .setContentTitle(senderName)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setPriority(Notification.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(pending)
        if (avatar != null) builder.setLargeIcon(avatar)
        manager.notify(("message:" + senderId).hashCode(), builder.build())
    }

    private fun showIncomingCall(callId: String, mode: String, callerName: String, avatarUrl: String?) {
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
        val avatar = loadAvatar(avatarUrl)
        if (avatar != null) builder.setLargeIcon(avatar)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val personBuilder = Person.Builder().setName(callerName).setImportant(true)
            if (avatar != null) personBuilder.setIcon(android.graphics.drawable.Icon.createWithBitmap(avatar))
            builder.setStyle(Notification.CallStyle.forIncomingCall(personBuilder.build(), decline, answer))
        }
        manager.notify(callId.hashCode(), builder.build())
    }
}
