/*
 * Glasses touchpad tap -> Helix. The Wearables toolkit (1.1.0) does not expose the capture button or touchpad to
 * apps, but a single tap on the Ray-Ban Meta touchpad is sent to the phone as a Bluetooth play/pause media key.
 * Android delivers media keys to the most recently active media session, so this app holds one (and plays a short
 * silence when started, to become the active one). Each tap calls [onTap].
 *
 * Unverified on hardware until tested: if the glasses route the tap to Meta AI instead, use the in-app buttons.
 */

package com.meta.wearable.dat.externalsampleapps.cameraaccess.helix

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.SystemClock
import android.util.Log
import android.view.KeyEvent

class HelixTap(context: Context, private val onTap: () -> Unit) {
  private val session = MediaSession(context.applicationContext, "HelixTap")
  private var lastTap = 0L

  init {
    session.setCallback(
        object : MediaSession.Callback() {
          override fun onMediaButtonEvent(intent: Intent): Boolean {
            val ev =
                if (android.os.Build.VERSION.SDK_INT >= 33)
                    intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT, KeyEvent::class.java)
                else @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT)
            if (ev == null || ev.action != KeyEvent.ACTION_DOWN || ev.repeatCount > 0) return true
            when (ev.keyCode) {
              KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE,
              KeyEvent.KEYCODE_MEDIA_PLAY,
              KeyEvent.KEYCODE_MEDIA_PAUSE,
              KeyEvent.KEYCODE_HEADSETHOOK -> fire("key ${ev.keyCode}")
              else -> return false
            }
            return true
          }

          // some stacks call these directly instead of onMediaButtonEvent
          override fun onPlay() = fire("onPlay")

          override fun onPause() = fire("onPause")
        })
    session.setPlaybackState(
        PlaybackState.Builder()
            .setActions(PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE)
            .setState(PlaybackState.STATE_PLAYING, 0, 1f)
            .build())
    session.isActive = true
  }

  private fun fire(why: String) {
    val now = SystemClock.elapsedRealtime()
    if (now - lastTap < 600) return // one physical tap can arrive as two events
    lastTap = now
    Log.d("HelixTap", "glasses tap ($why)")
    onTap()
  }

  /** Play ~300 ms of silence so Android treats this app as the active media app (media keys come here). */
  fun claimMediaKeys() {
    runCatching {
      val rate = 16_000
      val samples = ShortArray(rate * 3 / 10)
      val track =
          AudioTrack.Builder()
              .setAudioAttributes(
                  AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
              .setAudioFormat(
                  AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
              .setTransferMode(AudioTrack.MODE_STATIC)
              .setBufferSizeInBytes(samples.size * 2)
              .build()
      track.write(samples, 0, samples.size)
      track.setNotificationMarkerPosition(samples.size)
      track.setPlaybackPositionUpdateListener(
          object : AudioTrack.OnPlaybackPositionUpdateListener {
            override fun onMarkerReached(t: AudioTrack) {
              t.release()
            }

            override fun onPeriodicNotification(t: AudioTrack) {}
          })
      track.play()
      session.isActive = true
    }
        .onFailure { Log.w("HelixTap", "could not claim media keys", it) }
  }

  fun release() {
    session.isActive = false
    session.release()
  }
}
