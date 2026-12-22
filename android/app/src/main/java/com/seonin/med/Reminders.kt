package com.seonin.med

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.edit
import org.json.JSONArray
import org.json.JSONException
import java.text.ParseException
import java.text.SimpleDateFormat
import java.util.Locale

data class Reminder(val id: String, val at: Long, val label: String, val count: Int)

/** 화면(웹)이 넘겨준 일정에서 다음 알림을 고른다. 안드로이드 기능을 쓰지 않아 단위 시험이 된다. */
object ReminderPlan {
    private const val LATE_MS = 60 * 60 * 1000L

    fun parse(json: String): List<Reminder> = try {
        val a = JSONArray(json)
        val f = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US)
        (0 until a.length()).map { a.getJSONObject(it) }
            .mapNotNull { o -> f.parse(o.getString("at"))?.let { Reminder(o.getString("id"), it.time, o.getString("label"), o.getInt("count")) } }
            .distinctBy { it.id }.sortedBy { it.at }.take(100)
    } catch (_: JSONException) {
        emptyList()
    } catch (_: ParseException) {
        emptyList()
    }

    fun next(all: List<Reminder>, now: Long, shown: Set<String>): Reminder? = all.firstOrNull { it.at > now && it.id !in shown }

    /** 울릴 때가 됐고 아직 보여 주지 않은 알림. 한 시간 넘게 지난 것은 늦은 복용을 부추기지 않도록 버린다. */
    fun due(all: List<Reminder>, now: Long, shown: Set<String>): List<Reminder> = all.filter { it.at in (now - LATE_MS)..now && it.id !in shown }
}

object Reminders {
    private const val CHANNEL = "medication"

    private fun prefs(c: Context) = c.getSharedPreferences("reminders", Context.MODE_PRIVATE)
    private fun shown(c: Context) = prefs(c).getStringSet("shown", emptySet()).orEmpty()

    fun set(c: Context, json: String) {
        val all = ReminderPlan.parse(json)
        prefs(c).edit {
            putString("items", if (all.isEmpty()) "[]" else json)
            putStringSet("shown", shown(c).sorted().takeLast(60).toSet()) // 번호가 날짜로 시작해 정렬하면 오래된 것이 앞에 온다
        }
        schedule(c)
    }

    private fun items(c: Context) = ReminderPlan.parse(prefs(c).getString("items", "[]") ?: "[]")

    private fun intent(c: Context) = PendingIntent.getBroadcast(c, 1, Intent(c, ReminderReceiver::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    /** 알람은 항상 가장 가까운 것 하나만 건다. 울리고 나면 다음 것을 다시 건다. */
    fun schedule(c: Context) {
        val am = c.getSystemService(AlarmManager::class.java)
        val pi = intent(c)
        am.cancel(pi)
        val n = ReminderPlan.next(items(c), System.currentTimeMillis(), shown(c)) ?: return
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms()) {
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, n.at, pi)
        } else {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, n.at, pi)
        }
    }

    fun fire(c: Context) {
        val due = ReminderPlan.due(items(c), System.currentTimeMillis(), shown(c))
        due.forEach { notify(c, it) }
        prefs(c).edit { putStringSet("shown", shown(c) + due.map { it.id }) }
        schedule(c)
    }

    private fun notify(c: Context, r: Reminder) {
        val nm = c.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, c.getString(R.string.channel), NotificationManager.IMPORTANCE_HIGH))
        }
        val open = PendingIntent.getActivity(c, 2, Intent(c, MainActivity::class.java).putExtra(MainActivity.OPEN_TODAY, true).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        // 잠금 화면에 보일 수 있으므로 약 이름은 넣지 않는다.
        nm.notify(r.id.hashCode(), NotificationCompat.Builder(c, CHANNEL).setSmallIcon(R.drawable.ic_notify).setContentTitle("${r.label} 약 드실 시간입니다")
            .setContentText("약 ${r.count}개를 확인하고 기록해 주세요.").setContentIntent(open).setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_REMINDER).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build())
    }
}

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = Reminders.fire(context)
}

/** 다시 켜거나, 앱을 새로 깔거나, 시계를 바꾸면 알람이 사라지므로 다시 건다. */
class RescheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action in setOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED, Intent.ACTION_TIME_CHANGED, Intent.ACTION_TIMEZONE_CHANGED)) Reminders.fire(context)
    }
}
