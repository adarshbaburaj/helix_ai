/*
 * Helix bridge support: settings, WAV/JPEG encoding, spoken-answer playback, UI state.
 */

package com.meta.wearable.dat.externalsampleapps.cameraaccess.helix

import android.content.Context
import android.graphics.Bitmap
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.util.Log
import com.meta.wearable.dat.externalsampleapps.cameraaccess.BuildConfig
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

enum class HelixPhase {
  IDLE,
  LISTENING,
  THINKING,
  ANSWERED,
  FAILED,
}

data class HelixUiState(
    val phase: HelixPhase = HelixPhase.IDLE,
    val micActive: Boolean = false,
    val photo: Bitmap? = null,
    val answer: HelixAnswer? = null,
    val error: String? = null,
    val baseUrl: String = "",
    val autoSendPhotos: Boolean = true,
    val healthMessage: String? = null,
) {
  val isBusy: Boolean
    get() = phase == HelixPhase.LISTENING || phase == HelixPhase.THINKING
}

class HelixSettings(context: Context) {
  private val prefs = context.applicationContext.getSharedPreferences("helix", Context.MODE_PRIVATE)

  var baseUrl: String
    get() = prefs.getString(KEY_URL, null) ?: BuildConfig.HELIX_BASE_URL
    set(value) = prefs.edit().putString(KEY_URL, normalize(value)).apply()

  var autoSendPhotos: Boolean
    get() = prefs.getBoolean(KEY_AUTO, true)
    set(value) = prefs.edit().putBoolean(KEY_AUTO, value).apply()

  companion object {
    private const val KEY_URL = "base_url"
    private const val KEY_AUTO = "auto_send_photos"

    /** Accepts "10.0.0.5", "10.0.0.5:8000" or a full URL; defaults to http and port 8000. */
    fun normalize(raw: String): String {
      var s = raw.trim().trimEnd('/')
      if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://$s"
      val hostPart = s.substringAfter("://")
      if (!hostPart.contains(':')) s = "$s:8000"
      return s
    }
  }
}

object HelixMedia {
  /** 16-bit mono little-endian PCM to a WAV file. */
  fun wavFromPcm16Mono(pcm: ByteArray, sampleRate: Int): ByteArray {
    val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
    header.put("RIFF".toByteArray())
    header.putInt(36 + pcm.size)
    header.put("WAVE".toByteArray())
    header.put("fmt ".toByteArray())
    header.putInt(16)
    header.putShort(1) // PCM
    header.putShort(1) // mono
    header.putInt(sampleRate)
    header.putInt(sampleRate * 2)
    header.putShort(2)
    header.putShort(16)
    header.put("data".toByteArray())
    header.putInt(pcm.size)
    return header.array() + pcm
  }

  /** Downscale to at most [maxSide] px and JPEG-encode; keeps labels readable, uploads fast. */
  fun jpeg(bitmap: Bitmap, maxSide: Int = 1600, quality: Int = 88): ByteArray {
    val longest = maxOf(bitmap.width, bitmap.height)
    val scaled =
        if (longest > maxSide) {
          val f = maxSide.toFloat() / longest
          Bitmap.createScaledBitmap(bitmap, (bitmap.width * f).toInt(), (bitmap.height * f).toInt(), true)
        } else bitmap
    return ByteArrayOutputStream().use { out ->
      scaled.compress(Bitmap.CompressFormat.JPEG, quality, out)
      out.toByteArray()
    }
  }
}

/**
 * Plays the spoken answer as media audio. With the glasses connected as the phone's media output,
 * it comes out of the glasses speakers.
 */
class HelixVoicePlayer {
  private var player: MediaPlayer? = null
  private var lastUrl: String? = null

  fun play(url: String) {
    stop()
    lastUrl = url
    player =
        MediaPlayer().apply {
          setAudioAttributes(
              AudioAttributes.Builder()
                  .setUsage(AudioAttributes.USAGE_MEDIA)
                  .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                  .build())
          setOnPreparedListener { it.start() }
          setOnCompletionListener { stop() }
          setOnErrorListener { _, what, extra ->
            Log.w("HelixBridge", "voice playback error $what/$extra for $url")
            stop()
            true
          }
          try {
            setDataSource(url)
            prepareAsync()
          } catch (e: Exception) {
            Log.w("HelixBridge", "voice playback failed for $url", e)
            stop()
          }
        }
  }

  fun replay() {
    lastUrl?.let { play(it) }
  }

  fun stop() {
    player?.runCatching {
      if (isPlaying) stop()
      release()
    }
    player = null
  }
}
