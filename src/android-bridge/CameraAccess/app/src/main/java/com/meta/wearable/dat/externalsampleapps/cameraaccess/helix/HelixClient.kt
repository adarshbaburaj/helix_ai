/*
 * Helix bridge: sends a glasses photo and/or a spoken question to the Helix backend
 * (POST /api/field/turn, /api/field/capture) and parses the answer. All answer text is generated server-side.
 */

package com.meta.wearable.dat.externalsampleapps.cameraaccess.helix

import android.util.Log
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

data class HelixAnswer(
    val question: String,
    val answer: String,
    /** Answer plus sources and confidence, formatted by the server. */
    val text: String,
    val confidenceLabel: String,
    /** Relative URL (e.g. /api/media/tts_x.mp3) of the spoken answer, if TTS is on. */
    val voiceUrl: String?,
    val voiceError: String?,
    val transcript: String?,
    val totalSeconds: Double?,
)

object HelixClient {
  private const val TAG = "HelixBridge"

  /** GET /api/health; returns a short status string. */
  suspend fun health(baseUrl: String): Result<String> =
      withContext(Dispatchers.IO) {
        runCatching {
          val conn = URL("${baseUrl.trimEnd('/')}/api/health").openConnection() as HttpURLConnection
          conn.connectTimeout = 4_000
          conn.readTimeout = 8_000
          try {
            val code = conn.responseCode
            val body = readBody(conn, code)
            if (code !in 200..299) error("HTTP $code ${body.take(120)}")
            body.take(160)
          } finally {
            conn.disconnect()
          }
        }
      }

  private fun multipart(): Pair<String, ByteArrayOutputStream> = "helix${System.nanoTime()}" to ByteArrayOutputStream()

  private fun ByteArrayOutputStream.field(boundary: String, name: String, value: String) {
    write("--$boundary\r\n".toByteArray())
    write("Content-Disposition: form-data; name=\"$name\"\r\n\r\n".toByteArray())
    write(value.toByteArray(Charsets.UTF_8))
    write("\r\n".toByteArray())
  }

  private fun ByteArrayOutputStream.file(boundary: String, name: String, filename: String, mime: String, data: ByteArray) {
    write("--$boundary\r\n".toByteArray())
    write("Content-Disposition: form-data; name=\"$name\"; filename=\"$filename\"\r\n".toByteArray())
    write("Content-Type: $mime\r\n\r\n".toByteArray())
    write(data)
    write("\r\n".toByteArray())
  }

  private fun post(url: String, contentType: String, payload: ByteArray, readTimeout: Int = 120_000): String {
    val conn = URL(url).openConnection() as HttpURLConnection
    conn.requestMethod = "POST"
    conn.doOutput = true
    conn.connectTimeout = 6_000
    conn.readTimeout = readTimeout
    conn.setRequestProperty("Content-Type", contentType)
    conn.setFixedLengthStreamingMode(payload.size)
    try {
      conn.outputStream.use { it.write(payload) }
      val code = conn.responseCode
      val response = readBody(conn, code)
      if (code !in 200..299) {
        val detail = runCatching { JSONObject(response).optString("detail") }.getOrNull()
        error("Helix HTTP $code: ${detail?.ifBlank { null } ?: response.take(200)}")
      }
      return response
    } finally {
      conn.disconnect()
    }
  }

  private fun get(url: String, readTimeout: Int = 25_000): Pair<Int, String> {
    val conn = URL(url).openConnection() as HttpURLConnection
    conn.connectTimeout = 4_000
    conn.readTimeout = readTimeout
    try {
      val code = conn.responseCode
      return code to readBody(conn, code)
    } finally {
      conn.disconnect()
    }
  }

  /**
   * POST /api/field/turn: the same pipeline as the dashboard chat (speech-to-text, photo label check,
   * team memory, references to the photographed product). The answer also appears live on the dashboard.
   */
  suspend fun ask(
      baseUrl: String,
      jpeg: ByteArray?,
      wav: ByteArray?,
      text: String? = null,
  ): Result<HelixAnswer> =
      withContext(Dispatchers.IO) {
        runCatching {
          val (b, body) = multipart()
          body.field(b, "source", "glasses")
          body.field(b, "user", "glasses")
          body.field(b, "speak", "true")
          if (!text.isNullOrBlank()) body.field(b, "text", text)
          else if (wav == null) body.field(b, "text", "What is this product?")
          jpeg?.let { body.file(b, "image", "glasses.jpg", "image/jpeg", it) }
          wav?.let { body.file(b, "audio", "question.wav", "audio/wav", it) }
          body.write("--$b--\r\n".toByteArray())
          Log.d(TAG, "POST field/turn image=${jpeg?.size ?: 0}B audio=${wav?.size ?: 0}B")
          val o = JSONObject(post("${baseUrl.trimEnd('/')}/api/field/turn", "multipart/form-data; boundary=$b", body.toByteArray()))
          val res = o.optJSONObject("result") ?: JSONObject()
          val turnId = o.optInt("turn_id", -1)
          // the spoken answer is synthesised in the background; wait for it briefly
          val voiceUrl =
              if (turnId > 0)
                  runCatching {
                        val (code, v) = get("${baseUrl.trimEnd('/')}/api/field/voice/$turnId?timeout=20")
                        if (code in 200..299) JSONObject(v).optString("voice_url").ifBlank { null } else null
                      }
                      .getOrNull()
              else null
          HelixAnswer(
              question = o.optString("question"),
              answer = res.optString("answer"),
              text = res.optString("answer"),
              confidenceLabel = res.optString("confidence_label"),
              voiceUrl = voiceUrl,
              voiceError = null,
              transcript = o.optJSONObject("transcript")?.optString("text")?.ifBlank { null },
              totalSeconds = o.optJSONObject("timings")?.optDouble("t_request_s")?.takeIf { !it.isNaN() },
          )
        }
      }

  /** POST /api/field/capture: photo only. Returns the registry-confirmed product read from the label, if any. */
  suspend fun capture(baseUrl: String, jpeg: ByteArray): Result<String?> =
      withContext(Dispatchers.IO) {
        runCatching {
          val (b, body) = multipart()
          body.field(b, "source", "glasses")
          body.file(b, "image", "glasses.jpg", "image/jpeg", jpeg)
          body.write("--$b--\r\n".toByteArray())
          val o =
              JSONObject(
                  post("${baseUrl.trimEnd('/')}/api/field/capture", "multipart/form-data; boundary=$b", body.toByteArray(), 30_000))
          // Swiss German read-out of the product (what it is, where to use it, speed, warnings), made by the server
          val spoken = o.optJSONObject("spoken")?.optString("gsw").orEmpty()
          val conf = o.optJSONArray("confirmed")
          if (spoken.isNotBlank()) spoken
          else if (conf != null && conf.length() > 0) {
            val c = conf.getJSONObject(0)
            "${c.optString("item")}, ${c.optString("mat_no")}"
          } else null
        }
      }

  /** POST /api/field/speak: voice for a line (e.g. an answer asked on the dashboard). Returns a relative URL. */
  suspend fun speak(baseUrl: String, text: String, lang: String?): Result<String?> =
      withContext(Dispatchers.IO) {
        runCatching {
          val payload = JSONObject().put("text", text).put("lang", lang ?: "en").toString().toByteArray()
          JSONObject(post("${baseUrl.trimEnd('/')}/api/field/speak", "application/json", payload, 30_000))
              .optString("voice_url")
              .ifBlank { null }
        }
      }

  data class RecentTurn(val turnId: Int, val source: String, val voice: String, val lang: String?)

  /** GET /api/field/recent?after=: turns newer than [after] (polled to speak dashboard answers on the glasses). */
  suspend fun recent(baseUrl: String, after: Int): Result<Pair<Int, List<RecentTurn>>> =
      withContext(Dispatchers.IO) {
        runCatching {
          val (code, body) = get("${baseUrl.trimEnd('/')}/api/field/recent?after=$after", 5_000)
          if (code !in 200..299) error("HTTP $code")
          val o = JSONObject(body)
          val arr = o.optJSONArray("turns")
          val list =
              (0 until (arr?.length() ?: 0)).map { i ->
                val t = arr!!.getJSONObject(i)
                RecentTurn(t.optInt("turn_id"), t.optString("source"), t.optString("voice"), t.optString("lang").ifBlank { null })
              }
          o.optInt("last", after) to list
        }
      }

  data class GlassesCommand(val n: Int, val kind: String?, val fresh: Boolean)

  /** GET /api/glasses/command?after=: the newest dashboard command (photo / listen / send). */
  suspend fun command(baseUrl: String, after: Int): Result<GlassesCommand> =
      withContext(Dispatchers.IO) {
        runCatching {
          val (code, body) = get("${baseUrl.trimEnd('/')}/api/glasses/command?after=$after", 4_000)
          if (code !in 200..299) error("HTTP $code")
          val o = JSONObject(body)
          GlassesCommand(o.optInt("n"), o.optString("kind").ifBlank { null }, o.optBoolean("fresh"))
        }
      }

  private fun readBody(conn: HttpURLConnection, code: Int): String {
    val stream = if (code in 200..299) conn.inputStream else conn.errorStream
    return stream?.bufferedReader()?.use { it.readText() } ?: ""
  }
}
