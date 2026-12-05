/*
 * Live view to the Helix dashboard: while the preview runs, copy the decoded frame from the preview
 * Surface (PixelCopy), JPEG it small and POST it to /api/glasses/frame (~3 per second).
 */

package com.meta.wearable.dat.externalsampleapps.cameraaccess.helix

import android.graphics.Bitmap
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import android.view.PixelCopy
import android.view.Surface
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL
import kotlin.coroutines.resume
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine

class HelixFramePump(
    private val scope: CoroutineScope,
    private val surface: () -> Surface?,
    private val videoSize: () -> Pair<Int, Int>?,
    private val baseUrl: () -> String,
    private val enabled: () -> Boolean,
) {
  companion object {
    private const val TAG = "HelixBridge"
    private const val INTERVAL_MS = 330L
    private const val WIDTH = 640
  }

  private val copyThread = HandlerThread("helix-pixelcopy").apply { start() }
  private val copyHandler = Handler(copyThread.looper)
  private var job: Job? = null
  private var failures = 0

  fun start() {
    if (job?.isActive == true) return
    job =
        scope.launch(Dispatchers.IO) {
          while (isActive) {
            if (enabled()) {
              runCatching { pumpOnce() }
                  .onFailure {
                    if (failures++ % 20 == 0) Log.w(TAG, "live frame failed (${failures}x): $it")
                  }
            }
            delay(INTERVAL_MS)
          }
        }
  }

  fun close() {
    job?.cancel()
    copyThread.quitSafely()
  }

  private suspend fun pumpOnce() {
    val s = surface()?.takeIf { it.isValid } ?: return
    val (w, h) = videoSize() ?: return
    if (w <= 0 || h <= 0) return
    val bmp = Bitmap.createBitmap(WIDTH, (WIDTH.toFloat() * h / w).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
    try {
      val ok = suspendCancellableCoroutine { cont ->
        try {
          PixelCopy.request(s, bmp, { r -> if (cont.isActive) cont.resume(r == PixelCopy.SUCCESS) }, copyHandler)
        } catch (e: IllegalArgumentException) {
          if (cont.isActive) cont.resume(false)
        }
      }
      if (!ok) return
      val jpeg = ByteArrayOutputStream().use { out ->
        bmp.compress(Bitmap.CompressFormat.JPEG, 70, out)
        out.toByteArray()
      }
      post(jpeg)
      failures = 0
    } finally {
      bmp.recycle()
    }
  }

  private fun post(jpeg: ByteArray) {
    val boundary = "frame${System.nanoTime()}"
    val head =
        ("--$boundary\r\nContent-Disposition: form-data; name=\"image\"; filename=\"frame.jpg\"\r\n" +
                "Content-Type: image/jpeg\r\n\r\n")
            .toByteArray()
    val tail = "\r\n--$boundary--\r\n".toByteArray()
    val conn = URL("${baseUrl().trimEnd('/')}/api/glasses/frame").openConnection() as HttpURLConnection
    conn.requestMethod = "POST"
    conn.doOutput = true
    conn.connectTimeout = 2_000
    conn.readTimeout = 3_000
    conn.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
    conn.setFixedLengthStreamingMode(head.size + jpeg.size + tail.size)
    try {
      conn.outputStream.use {
        it.write(head)
        it.write(jpeg)
        it.write(tail)
      }
      val code = conn.responseCode
      if (code !in 200..299) error("HTTP $code")
      conn.inputStream.close()
    } finally {
      conn.disconnect()
    }
  }
}
