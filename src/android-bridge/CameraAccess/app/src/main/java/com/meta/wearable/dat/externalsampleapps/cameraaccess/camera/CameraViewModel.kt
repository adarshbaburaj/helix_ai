/*
 * Copyright (c) Meta Platforms, Inc. and affiliates.
 * All rights reserved.
 *
 * This source code is licensed under the license found in the
 * LICENSE file in the root directory of this source tree.
 */

// CameraViewModel - DAT camera lifecycle, capture, and recording
//
// Drives the camera screen by exercising the SDK's camera lifecycle as explicit steps: create and
// start a DeviceSession, add and start a Stream, capture a photo or record video, stop the stream,
// end the session. Owns the screen-scoped pieces — the DeviceSession, its Stream, the on-device
// HEVC preview decoder, and the passthrough video recorder. The UI binds to the SDK's own
// DeviceSessionState / StreamState so the sample shows the real state machine.

package com.meta.wearable.dat.externalsampleapps.cameraaccess.camera

import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.util.Log
import android.view.Surface
import androidx.exifinterface.media.ExifInterface
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.meta.wearable.dat.camera.Camera
import com.meta.wearable.dat.camera.Stream
import com.meta.wearable.dat.camera.addCamera
import com.meta.wearable.dat.camera.types.PhotoData
import com.meta.wearable.dat.camera.types.StreamConfiguration
import com.meta.wearable.dat.camera.types.StreamState
import com.meta.wearable.dat.camera.types.VideoFrame
import com.meta.wearable.dat.camera.types.VideoQuality
import com.meta.wearable.dat.core.Wearables
import com.meta.wearable.dat.core.selectors.DeviceSelector
import com.meta.wearable.dat.core.session.DeviceSession
import com.meta.wearable.dat.core.session.DeviceSessionState
import com.meta.wearable.dat.core.types.DeviceSessionError
import com.meta.wearable.dat.core.types.Permission
import com.meta.wearable.dat.core.types.PermissionStatus
import com.meta.wearable.dat.externalsampleapps.cameraaccess.R
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixClient
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixFramePump
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixMedia
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixPhase
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixSettings
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixTap
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixUiState
import com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixVoicePlayer
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.AudioInputHandler
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.HevcDecoder
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.HevcParameterSetCollector
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.RecordingResult
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.StreamingService
import com.meta.wearable.dat.externalsampleapps.cameraaccess.stream.VideoRecorder
import com.meta.wearable.dat.externalsampleapps.cameraaccess.wearables.WearablesViewModel
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

class CameraViewModel(
    application: Application,
    private val wearablesViewModel: WearablesViewModel,
) : AndroidViewModel(application) {

  companion object {
    private const val TAG = "CameraAccess:CameraViewModel"
    private const val FRAME_RATE = 24
    private const val KEYFRAME_WAIT_STEP_MS = 25L
    private const val KEYFRAME_WAIT_MAX_MS = 500L
    private const val SESSION_STOP_TIMEOUT_MS = 5_000L
    private const val STREAM_START_TIMEOUT_MS = 30_000L
    private const val HELIX_TAG = "HelixBridge"
    // ~0.4 s of 44.1 kHz 16-bit mono: shorter holds are treated as photo-only taps.
    private const val MIN_QUESTION_PCM_BYTES = 35_000
  }

  private class RecorderFrame(
      val data: ByteArray,
      val presentationTimeUs: Long,
      val width: Int,
      val height: Int,
      val isCodecConfig: Boolean,
  )

  private val deviceSelector: DeviceSelector = wearablesViewModel.deviceSelector

  private val _uiState = MutableStateFlow(CameraUiState())
  val uiState: StateFlow<CameraUiState> = _uiState.asStateFlow()

  private var session: DeviceSession? = null
  private var retrySessionJob: Job? = null
  private var retryAfterSessionStop = false
  private var camera: Camera? = null
  private var stream: Stream? = null

  // Recording pieces. The single compressed-HEVC stream feeds both the on-screen decoder and the
  // passthrough MP4 writer.
  private val audioInputHandler = AudioInputHandler(application)
  private val videoRecorder = VideoRecorder(application, viewModelScope)

  // Helix bridge: photo + spoken question -> /api/ask_multimodal -> answer card + spoken answer.
  private val helixSettings = HelixSettings(application)
  private val helixVoice = HelixVoicePlayer()
  private val _helix =
      MutableStateFlow(
          HelixUiState(
              baseUrl = helixSettings.baseUrl,
              autoSendPhotos = helixSettings.autoSendPhotos,
          ))
  val helixState: StateFlow<HelixUiState> = _helix.asStateFlow()
  private var askRelease: CompletableDeferred<Unit>? = null
  @Volatile private var lastVideoSize: Pair<Int, Int>? = null
  // Live view to the dashboard while the preview is streaming.
  private val framePump =
      HelixFramePump(
          scope = viewModelScope,
          surface = { decoderSurface },
          videoSize = { lastVideoSize },
          baseUrl = { helixSettings.baseUrl },
          enabled = { _uiState.value.isStreaming && _uiState.value.hasReceivedFirstFrame },
      )
  private var helixJob: Job? = null
  // Glasses touchpad tap (Bluetooth play/pause): 1st tap photo, 2nd tap listen, 3rd tap send.
  private val helixTap = HelixTap(application) { viewModelScope.launch { onGlassesTap() } }
  private var lastPhotoAt = 0L
  // Commands from the dashboard chat (📷 photo / listen / send), polled ~1/s.
  private val commandJob =
      viewModelScope.launch {
        var last = -1
        while (true) {
          delay(900)
          HelixClient.command(helixSettings.baseUrl, maxOf(last, 0)).onSuccess { c ->
            if (last >= 0 && c.fresh && c.n > last) {
              Log.d(HELIX_TAG, "dashboard command ${c.kind} #${c.n}")
              when (c.kind) {
                "photo" -> capturePhotoForHelix()
                "listen" -> startVoiceAsk()
                "send" -> finishAsk()
              }
            }
            last = c.n
          }
        }
      }

  // Answers asked on the dashboard (typed / space bar on the Mac) are spoken in the glasses too.
  private val dashboardVoiceJob =
      viewModelScope.launch {
        var last = -1
        while (true) {
          delay(2_000)
          val base = helixSettings.baseUrl
          HelixClient.recent(base, maxOf(last, 0)).onSuccess { (lastId, turns) ->
            if (last >= 0) {
              turns
                  .lastOrNull { it.source != "glasses" && it.voice.isNotBlank() }
                  ?.let { t ->
                    if (!_helix.value.isBusy)
                        HelixClient.speak(base, t.voice, t.lang).onSuccess { url ->
                          url?.let { helixVoice.play(base.trimEnd('/') + it) }
                        }
                  }
            }
            last = lastId
          }
        }
      }

  // Preview decode runs off the main thread; single-threaded so frames stay in order.
  private val frameDispatcher = Dispatchers.Default.limitedParallelism(1)

  // Recording muxes on a serialized dispatcher fed by an unbounded channel, so it never stalls the
  // live preview and keeps frames in order.
  private val recorderDispatcher = Dispatchers.Default.limitedParallelism(1)
  private val recorderChannel = Channel<RecorderFrame>(Channel.UNLIMITED)

  // Guards decoder create/teardown so a frame can't bind a new decoder to a Surface that
  // setSurface(null) just released — the @Volatile refs alone can't fix that check-then-act.
  private val decoderLock = Any()

  // @Volatile: single refs shared by the frame-collector and main threads, nulled at teardown.
  @Volatile private var hevcDecoder: HevcDecoder? = null
  @Volatile private var decoderSurface: Surface? = null

  // Accumulates the stream's HEVC parameter sets (VPS/SPS/PPS) so a recording (or decoder) started
  // mid-stream can be primed with a complete format. The SDK emits the VPS once at stream start, so
  // a partial set yields an unfinalizable file ("Missing codec specific data"). Internally
  // synchronized.
  private val csdCollector = HevcParameterSetCollector()

  private var sessionStateJob: Job? = null
  private var sessionErrorJob: Job? = null
  private var videoJob: Job? = null
  private var streamStateJob: Job? = null
  private var streamErrorJob: Job? = null
  private var streamStartupJob: Job? = null

  init {
    videoRecorder.setAudioInputHandler(audioInputHandler)
    framePump.start()

    // Drain recording frames off the preview thread.
    viewModelScope.launch(recorderDispatcher) {
      for (frame in recorderChannel) {
        videoRecorder.writeCompressedFrame(
            frame.data,
            frame.presentationTimeUs,
            frame.width,
            frame.height,
            frame.isCodecConfig,
        )
      }
    }

    // Mirror the recorder's intent/elapsed into UI state.
    viewModelScope.launch {
      videoRecorder.isRecording.collect { recording ->
        _uiState.update { it.copy(isRecording = recording) }
      }
    }
    viewModelScope.launch {
      videoRecorder.recordingElapsedSeconds.collect { seconds ->
        _uiState.update { it.copy(recordingElapsedSeconds = seconds) }
      }
    }
    viewModelScope.launch {
      videoRecorder.audioActive.collect { active ->
        if (!active && videoRecorder.isRecording.value && _uiState.value.includeAudioInStream) {
          _uiState.update { it.copy(includeAudioInStream = false) }
        }
      }
    }

    // Keyed on the same predicate the scaffold navigates on, so a cancelled unregistration — which
    // reverts to REGISTERED — leaves an in-flight session untouched.
    viewModelScope.launch {
      wearablesViewModel.uiState
          .map { it.isRegistered }
          .distinctUntilChanged()
          .collect { isRegistered -> if (!isRegistered) handleUnregistered() }
    }

    viewModelScope.launch {
      deviceSelector.activeDeviceFlow().distinctUntilChanged().collect {
        _uiState.update { state -> state.copy(isDATAppUpdateRequired = false) }
      }
    }
  }

  // MARK: - Surface

  fun setSurface(surface: Surface?) {
    synchronized(decoderLock) {
      decoderSurface = surface
      if (surface == null) {
        hevcDecoder?.stop()
        hevcDecoder = null
      }
    }
  }

  // MARK: - Lifecycle step 1: session

  /** Creates and starts a [DeviceSession] (no stream yet). */
  fun startSession() {
    if (_uiState.value.hasSession) return
    _uiState.update { it.copy(isDATAppUpdateRequired = false) }
    Wearables.createSession(deviceSelector)
        .onSuccess { created ->
          session = created
          // Subscribe before start() so no initial transitions are missed.
          observeSession(created)
          _uiState.update { it.copy(sessionState = DeviceSessionState.STARTING) }
          created.start()
        }
        .onFailure { error, _ ->
          Log.e(TAG, "Failed to start session: ${error.description}")
          _uiState.update {
            it.copy(
                isDATAppUpdateRequired =
                    it.isDATAppUpdateRequired ||
                        error == DeviceSessionError.DAT_APP_ON_THE_GLASSES_UPDATE_REQUIRED,
            )
          }
          wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
          cleanupSession()
        }
  }

  /** Stops the session that delivered the one-shot update error, then starts a fresh one. */
  fun retrySession() {
    if (session == null) {
      startSession()
      return
    }
    if (retrySessionJob?.isActive == true) return

    val current = session ?: return
    retryAfterSessionStop = true
    if (current.state.value == DeviceSessionState.STOPPED) {
      // The SDK has already reached its terminal state; there may be no new observer emission.
      _uiState.update { it.copy(sessionState = DeviceSessionState.STOPPED) }
      handleSessionStopped(current)
      return
    }

    retrySessionJob = viewModelScope.launch {
      if (
          current.state.value != DeviceSessionState.STOPPED &&
              current.state.value != DeviceSessionState.STOPPING
      ) {
        current.stop()
      }
      val stopped =
          withTimeoutOrNull(SESSION_STOP_TIMEOUT_MS) {
            current.state.first { it == DeviceSessionState.STOPPED }
          }
      if (stopped == null && current.state.value != DeviceSessionState.STOPPED) {
        retryAfterSessionStop = false
        retrySessionJob = null
        Log.e(TAG, "Timed out waiting for the session to stop before retrying")
        // Leave the recovery CTA available to retry; the next tap can wait for an already-stopping
        // session without issuing a second stop request.
        wearablesViewModel.setRecentError(
            getApplication<Application>().getString(R.string.error_session_retry_stop_timeout),
        )
        return@launch
      }
    }
  }

  /**
   * Ends the device session. The stream and any in-progress recording are not torn down here
   * directly — stopping the session drives the SDK's stream to a terminal state, which the
   * stream-state collector observes (see [onStreamTerminated]) to stop recording and release stream
   * resources.
   */
  fun endSession() {
    retryAfterSessionStop = false
    retrySessionJob?.cancel()
    retrySessionJob = null
    streamStartupJob?.cancel()
    streamStartupJob = null
    _uiState.update { it.copy(isDATAppUpdateRequired = false) }
    val current = session ?: return
    _uiState.update { it.copy(sessionState = DeviceSessionState.STOPPING) }
    current.stop()
  }

  private fun observeSession(session: DeviceSession) {
    sessionStateJob = viewModelScope.launch {
      session.state.collect { state ->
        _uiState.update { it.copy(sessionState = state) }
        if (state == DeviceSessionState.STOPPED) {
          handleSessionStopped(session)
        }
      }
    }
    sessionErrorJob?.cancel()
    sessionErrorJob = viewModelScope.launch {
      session.errors.collect { error ->
        // All session errors surface through the snackbar, including
        // DAT_APP_ON_THE_GLASSES_UPDATE_REQUIRED, which the SDK delivers as a one-shot event.
        Log.e(TAG, "Session error: ${error.description}")
        _uiState.update {
          it.copy(
              isDATAppUpdateRequired =
                  it.isDATAppUpdateRequired ||
                      error == DeviceSessionError.DAT_APP_ON_THE_GLASSES_UPDATE_REQUIRED,
          )
        }
        wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
      }
    }
  }

  private fun handleSessionStopped(stoppedSession: DeviceSession) {
    if (session !== stoppedSession) return
    val shouldRetry = retryAfterSessionStop
    retryAfterSessionStop = false
    cleanupSession()
    if (shouldRetry) startSession()
  }

  private fun cleanupSession() {
    sessionStateJob?.cancel()
    sessionStateJob = null
    session = null
  }

  // MARK: - Lifecycle step 2: stream (preview)

  /**
   * Starts the camera stream (preview). Requires an active session. Camera permission is checked
   * first (a query, no redirect); if it isn't granted, the actual request — which redirects to the
   * Meta AI app — is deferred to [confirmCameraPermissionRedirect] so the app-switch is confirmed.
   */
  fun startStreaming() {
    helixTap.claimMediaKeys()
    if (!_uiState.value.isSessionActive) {
      wearablesViewModel.setRecentError(
          getApplication<Application>().getString(R.string.error_start_session_first),
      )
      return
    }
    if (stream != null || _uiState.value.isStartingStream) return
    _uiState.update { it.copy(isStartingStream = true) }
    viewModelScope.launch {
      try {
        Wearables.checkPermissionStatus(Permission.CAMERA)
            .onSuccess { status ->
              if (status == PermissionStatus.Granted) {
                beginStream()
              } else {
                _uiState.update { it.copy(showCameraPermissionRedirectConfirm = true) }
              }
            }
            .onFailure { error, _ ->
              Log.e(TAG, "Failed to check camera permission: ${error.description}")
              wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
            }
      } finally {
        _uiState.update { it.copy(isStartingStream = false) }
      }
    }
  }

  /** Confirmed from the permission prompt: requests camera access, then starts the stream. */
  fun confirmCameraPermissionRedirect(
      requestPermission: suspend (Permission) -> PermissionStatus,
  ) {
    _uiState.update { it.copy(showCameraPermissionRedirectConfirm = false) }
    if (!_uiState.value.isSessionActive || stream != null) return
    viewModelScope.launch {
      val status = requestPermission(Permission.CAMERA)
      if (status == PermissionStatus.Granted) {
        beginStream()
      } else {
        wearablesViewModel.setRecentError(
            getApplication<Application>().getString(R.string.error_camera_permission_denied),
        )
      }
    }
  }

  fun cancelCameraPermissionRedirect() {
    _uiState.update { it.copy(showCameraPermissionRedirectConfirm = false) }
  }

  private fun beginStream() {
    val current = session ?: return
    // Permission checks may finish after the user has ended the session.
    if (stream != null || current.state.value != DeviceSessionState.STARTED) return
    // Foreground service keeps the stream/recording alive while backgrounded.
    StreamingService.start(getApplication())
    current
        .addCamera(
            StreamConfiguration(
                videoQuality = VideoQuality.MEDIUM,
                frameRate = FRAME_RATE,
                // Compressed HEVC so frames feed both the on-screen decoder and the passthrough
                // MP4 writer.
                compressVideo = true,
            ),
        )
        .onSuccess { addedCamera ->
          camera = addedCamera
          val added = addedCamera.stream
          stream = added
          // Subscribe before start() so no initial transitions are missed.
          setupStreamListeners(added)
          _uiState.update { it.copy(streamState = StreamState.STARTING) }
          added
              .start()
              .onSuccess { watchStreamStartup(added) }
              .onFailure { error, _ ->
                Log.e(TAG, "Failed to start stream: ${error.description}")
                wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
                // A failed start leaves the stream attached and the FGS running — tear both down so
                // the UI doesn't stick at STARTING, matching the addCamera() failure path below.
                clearStreamResources()
              }
        }
        .onFailure { error, _ ->
          Log.e(TAG, "Failed to add camera: ${error.description}")
          StreamingService.stop(getApplication())
          wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
        }
  }

  /** Stops the camera stream but keeps the [DeviceSession] connected. */
  fun stopStreaming() {
    val current = camera ?: return
    streamStartupJob?.cancel()
    streamStartupJob = null
    _uiState.update { it.copy(streamState = StreamState.STOPPING) }
    current.stop()
    // The stream-state collector converges teardown when STOPPED/CLOSED arrives.
  }

  private fun watchStreamStartup(startedStream: Stream) {
    streamStartupJob?.cancel()
    streamStartupJob = viewModelScope.launch {
      val ready =
          withTimeoutOrNull(STREAM_START_TIMEOUT_MS) {
            // A user pause is intentional, so it must not be treated as a connection timeout.
            uiState.first { it.hasReceivedFirstFrame || it.isPaused }
          }
      if (ready == null && stream === startedStream && !_uiState.value.hasReceivedFirstFrame) {
        Log.e(TAG, "Camera preview did not deliver a frame within ${STREAM_START_TIMEOUT_MS}ms")
        streamStartupJob = null
        clearStreamResources()
        wearablesViewModel.setRecentError(
            getApplication<Application>().getString(R.string.error_stream_start_timeout),
        )
      }
    }
  }

  private fun setupStreamListeners(stream: Stream) {
    videoJob =
        viewModelScope.launch(frameDispatcher) {
          stream.videoStream.collect { handleVideoFrame(it) }
        }
    streamStateJob = viewModelScope.launch {
      // state replays its current value (STOPPED) on subscribe, and we subscribe before start().
      var hasBeenActive = false
      stream.state.collect { state ->
        _uiState.update { it.copy(streamState = state) }
        val isTerminal = state == StreamState.STOPPED || state == StreamState.CLOSED
        if (!isTerminal) {
          hasBeenActive = true
        } else if (hasBeenActive) {
          hasBeenActive = false
          onStreamTerminated()
        }
      }
    }
    streamErrorJob = viewModelScope.launch {
      stream.errorStream.collect { error ->
        Log.e(TAG, "Stream error: ${error.description}")
        wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
      }
    }
  }

  private fun handleVideoFrame(videoFrame: VideoFrame) {
    if (!videoFrame.isCompressed) return

    val buffer = videoFrame.buffer
    val width = videoFrame.width
    val height = videoFrame.height
    val presentationTimeUs = videoFrame.presentationTimeUs
    if (width > 0 && height > 0) lastVideoSize = width to height

    val byteArray = ByteArray(buffer.remaining())
    val originalPosition = buffer.position()
    buffer.get(byteArray)
    buffer.position(originalPosition)

    // Accumulate the parameter sets so a recording (or decoder) started after stream start can be
    // primed with a complete VPS+SPS+PPS set.
    csdCollector.offer(byteArray)

    // Feed the preview decoder first so recorder muxing never delays it.
    // Lazily create the decoder once a Surface is available; it renders directly to it. Prime it
    // with the cached config in case the surface arrived after the config frame. Guarded so a
    // concurrent setSurface(null) can't leave a decoder bound to a released Surface.
    synchronized(decoderLock) {
      val surface = decoderSurface
      if (hevcDecoder == null && surface != null) {
        hevcDecoder =
            HevcDecoder().also { decoder ->
              decoder.start(width, height, surface)
              csdCollector.complete()?.let { decoder.decodeFrame(it, 0) }
            }
      }
      // Feed under the lock so teardown can't null the decoder between check and feed.
      hevcDecoder?.decodeFrame(byteArray, presentationTimeUs)
    }

    // Hand off to the recorder thread; never blocks the preview.
    if (videoRecorder.isRecording.value) {
      recorderChannel.trySend(
          RecorderFrame(byteArray, presentationTimeUs, width, height, videoFrame.isCodecConfig),
      )
    }

    if (!videoFrame.isCodecConfig && !_uiState.value.hasReceivedFirstFrame) {
      _uiState.update { it.copy(hasReceivedFirstFrame = true) }
    }
  }

  private fun onStreamTerminated() {
    // Finalize an in-progress recording before releasing the foreground service / wake lock, so the
    // MP4 mux on Dispatchers.IO isn't cut off when the stream stops while backgrounded.
    viewModelScope.launch {
      if (_uiState.value.isRecording) {
        stopVideoRecording()
      }
      try {
        videoRecorder.releaseGlassesAudioPrewarm()
      } catch (e: CancellationException) {
        throw e
      } catch (e: Exception) {
        Log.e(TAG, "onStreamTerminated glasses audio release failed", e)
      }
      clearStreamResources()
    }
  }

  private fun clearStreamResources() {
    streamStartupJob?.cancel()
    streamStartupJob = null
    videoJob?.cancel()
    videoJob = null
    streamStateJob?.cancel()
    streamStateJob = null
    streamErrorJob?.cancel()
    streamErrorJob = null
    synchronized(decoderLock) {
      hevcDecoder?.stop()
      hevcDecoder = null
    }
    csdCollector.reset()
    StreamingService.stop(getApplication())
    // STOPPED is restartable, so only stop() detaches the capability; without it the next
    // addCamera() fails with "a capability of this type is already active". Stopping the camera
    // cascades to its stream child.
    stopCamera(camera)
    camera = null
    stream = null
    _uiState.update { it.copy(streamState = StreamState.STOPPED, hasReceivedFirstFrame = false) }
  }

  /**
   * Stops the camera by closing it. Accepting a [java.io.Closeable] parameter satisfies the
   * AutoCloseableUse detector, which skips methods that take an AutoCloseable argument — the camera
   * outlives any single `use {}` block, so it is stopped explicitly here rather than auto-closed.
   */
  private fun stopCamera(capability: java.io.Closeable?) {
    capability?.close()
  }

  // MARK: - Capture

  fun capturePhoto() {
    if (_uiState.value.isCapturingPhoto || !_uiState.value.isStreaming) return
    viewModelScope.launch {
      val bitmap = grabPhoto() ?: return@launch
      if (helixSettings.autoSendPhotos && !_helix.value.isBusy) {
        // Photo goes straight to Helix; the answer card shows it (tap it for the full preview).
        helixVoice.stop()
        helixJob = viewModelScope.launch { sendToHelix(bitmap, null) }
      } else {
        _uiState.update { it.copy(activePreview = CapturePreview.Photo(bitmap)) }
      }
    }
  }

  /** Captures one full-resolution photo from the glasses; reports failures, returns null. */
  private suspend fun grabPhoto(): Bitmap? {
    val activeStream = stream ?: return null
    _uiState.update { it.copy(isCapturingPhoto = true) }
    var result: Bitmap? = null
    activeStream
        .capturePhoto()
        .onSuccess { photoData ->
          // Decode/rotate is CPU-bound and blocking; keep it off the main thread.
          result = withContext(Dispatchers.Default) { decodePhoto(photoData) }
          if (result == null) {
            wearablesViewModel.setRecentError(
                getApplication<Application>().getString(R.string.error_photo_capture_failed),
            )
          }
        }
        .onFailure { error, _ ->
          Log.e(TAG, "Failed to capture photo: ${error.description}")
          wearablesViewModel.setRecentError(error.getLocalizedDescription(getApplication()))
        }
    _uiState.update { it.copy(isCapturingPhoto = false) }
    return result
  }

  // MARK: - Helix (ask about what the glasses see)

  /**
   * Hold-to-ask pressed: grab a photo and record the question from the glasses mic until
   * [finishAsk]. A quick tap (no usable audio) sends the photo alone.
   */
  fun startAsk(requestRecordAudioPermission: suspend () -> Boolean) {
    val s = _uiState.value
    if (!s.isStreaming || s.isRecording || _helix.value.isBusy) return
    helixVoice.stop()
    val release = CompletableDeferred<Unit>()
    askRelease = release
    _helix.update {
      it.copy(phase = HelixPhase.LISTENING, micActive = false, error = null, answer = null)
    }
    helixJob =
        viewModelScope.launch {
          val photo = async { grabPhoto() }
          val pcm = ByteArrayOutputStream()
          var audioStarted = false
          var audioPrepared = false
          if (requestRecordAudioPermission() && !release.isCompleted) {
            audioPrepared = audioInputHandler.prepare()
            if (audioPrepared && !release.isCompleted) {
              audioInputHandler.pcmDataCallback = { data, offset, size ->
                synchronized(pcm) { pcm.write(data, offset, size) }
              }
              audioStarted = audioInputHandler.startRecording()
            }
          }
          Log.d(HELIX_TAG, "ask: mic prepared=$audioPrepared started=$audioStarted")
          _helix.update { it.copy(micActive = audioStarted) }
          release.await()
          if (audioPrepared) {
            withContext(Dispatchers.IO) { audioInputHandler.stopRecording() }
            audioInputHandler.pcmDataCallback = null
          }
          val pcmBytes = synchronized(pcm) { pcm.toByteArray() }
          val wav =
              if (pcmBytes.size >= MIN_QUESTION_PCM_BYTES) {
                HelixMedia.wavFromPcm16Mono(pcmBytes, AudioInputHandler.SAMPLE_RATE)
              } else null
          Log.d(HELIX_TAG, "ask: released, pcm=${pcmBytes.size}B wav=${wav != null}")
          sendToHelix(photo.await(), wav)
        }
  }

  /** Glasses tap: idle -> photo to Helix (dashboard); after a photo -> start listening; listening -> send. */
  private fun onGlassesTap() {
    val s = _uiState.value
    if (!s.isStreaming) {
      capturePhotoForHelix() // starts the camera first
      return
    }
    when {
      _helix.value.phase == HelixPhase.LISTENING -> finishAsk()
      _helix.value.isBusy -> Log.d(HELIX_TAG, "tap ignored: busy")
      System.currentTimeMillis() - lastPhotoAt < 90_000 -> startVoiceAsk()
      else -> capturePhotoForHelix()
    }
  }

  /** Session + preview running (starts them if needed; ~5-15 s the first time). */
  private suspend fun ensureCameraLive(): Boolean {
    if (_uiState.value.isStreaming && _uiState.value.hasReceivedFirstFrame) return true
    _helix.update { it.copy(phase = HelixPhase.THINKING, error = null, answer = null) }
    if (!_uiState.value.hasSession) startSession()
    var waited = 0
    while (!_uiState.value.isSessionActive && waited < 15_000) {
      delay(250)
      waited += 250
    }
    if (!_uiState.value.isSessionActive) return false
    if (!_uiState.value.hasStream) startStreaming()
    waited = 0
    while (!(_uiState.value.isStreaming && _uiState.value.hasReceivedFirstFrame) && waited < 20_000) {
      delay(250)
      waited += 250
    }
    return _uiState.value.isStreaming
  }

  private fun capturePhotoForHelix() {
    if (_uiState.value.isCapturingPhoto || _helix.value.phase == HelixPhase.LISTENING) return
    helixVoice.stop()
    helixJob =
        viewModelScope.launch {
          if (!ensureCameraLive()) {
            _helix.update {
              it.copy(phase = HelixPhase.FAILED, error = "Glasses camera not ready: check the glasses are connected, then try again.")
            }
            return@launch
          }
          val bitmap = grabPhoto() ?: return@launch
          lastPhotoAt = System.currentTimeMillis()
          sendToHelix(bitmap, null)
        }
  }

  /** Voice-only question (the product comes from the photo just sent); stopped by the next tap. */
  private fun startVoiceAsk() {
    val app = getApplication<Application>()
    if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
      _helix.update { it.copy(phase = HelixPhase.FAILED, error = "Allow the microphone once with the in-app Ask button.") }
      return
    }
    helixVoice.stop()
    val release = CompletableDeferred<Unit>()
    askRelease = release
    _helix.update { it.copy(phase = HelixPhase.LISTENING, micActive = false, error = null, answer = null) }
    helixJob =
        viewModelScope.launch {
          val pcm = ByteArrayOutputStream()
          val prepared = audioInputHandler.prepare()
          var started = false
          if (prepared && !release.isCompleted) {
            audioInputHandler.pcmDataCallback = { data, offset, size -> synchronized(pcm) { pcm.write(data, offset, size) } }
            started = audioInputHandler.startRecording()
          }
          _helix.update { it.copy(micActive = started) }
          release.await()
          if (prepared) {
            withContext(Dispatchers.IO) { audioInputHandler.stopRecording() }
            audioInputHandler.pcmDataCallback = null
          }
          val bytes = synchronized(pcm) { pcm.toByteArray() }
          val wav = if (bytes.size >= MIN_QUESTION_PCM_BYTES) HelixMedia.wavFromPcm16Mono(bytes, AudioInputHandler.SAMPLE_RATE) else null
          if (wav == null) {
            _helix.update { it.copy(phase = HelixPhase.FAILED, error = "No question heard. Tap, speak, tap again.") }
            return@launch
          }
          lastPhotoAt = 0L
          sendToHelix(null, wav)
        }
  }

  /** Hold-to-ask released. */
  fun finishAsk() {
    askRelease?.complete(Unit)
  }

  private suspend fun sendToHelix(photo: Bitmap?, wav: ByteArray?) {
    if (photo == null && wav == null) {
      _helix.update {
        it.copy(phase = HelixPhase.FAILED, error = "No photo or question was captured. Try again.")
      }
      return
    }
    _helix.update { it.copy(phase = HelixPhase.THINKING, photo = photo, answer = null, error = null) }
    val jpeg = photo?.let { withContext(Dispatchers.Default) { HelixMedia.jpeg(it) } }
    val base = helixSettings.baseUrl
    if (jpeg != null && wav == null) {
      // photo only: send it to the dashboard (label read + registry check); say what was confirmed
      lastPhotoAt = System.currentTimeMillis()
      HelixClient.capture(base, jpeg)
          .onSuccess { confirmed ->
            val line = confirmed ?: "Photo sent. Tap again to ask, or ask on the dashboard."
            _helix.update {
              it.copy(phase = HelixPhase.ANSWERED, answer = com.meta.wearable.dat.externalsampleapps.cameraaccess.helix.HelixAnswer(
                  question = "photo", answer = line, text = line, confidenceLabel = "", voiceUrl = null, voiceError = null,
                  transcript = null, totalSeconds = null))
            }
            if (confirmed != null) HelixClient.speak(base, confirmed, null).onSuccess { u -> u?.let { helixVoice.play(base.trimEnd('/') + it) } }
          }
          .onFailure { e -> _helix.update { it.copy(phase = HelixPhase.FAILED, error = e.message ?: e.toString()) } }
      return
    }
    HelixClient.ask(base, jpeg, wav)
        .onSuccess { answer ->
          _helix.update { it.copy(phase = HelixPhase.ANSWERED, answer = answer) }
          answer.voiceUrl?.let { helixVoice.play(base.trimEnd('/') + it) }
        }
        .onFailure { e ->
          Log.w(HELIX_TAG, "Helix request failed", e)
          val msg =
              when (e) {
                is java.net.ConnectException,
                is java.net.SocketTimeoutException,
                is java.net.NoRouteToHostException ->
                    "Can't reach Helix at $base. On the Mac: server running? USB: adb reverse tcp:8000 tcp:8001"
                else -> e.message ?: e.toString()
              }
          _helix.update { it.copy(phase = HelixPhase.FAILED, error = msg) }
        }
  }

  fun replayHelixVoice() = helixVoice.replay()

  fun dismissHelix() {
    if (_helix.value.isBusy) return
    helixVoice.stop()
    _helix.update { it.copy(phase = HelixPhase.IDLE, answer = null, error = null, photo = null) }
  }

  fun showHelixPhoto() {
    _helix.value.photo?.let { bmp ->
      _uiState.update { it.copy(activePreview = CapturePreview.Photo(bmp)) }
    }
  }

  fun updateHelixSettings(baseUrl: String, autoSendPhotos: Boolean) {
    helixSettings.baseUrl = baseUrl
    helixSettings.autoSendPhotos = autoSendPhotos
    _helix.update {
      it.copy(
          baseUrl = helixSettings.baseUrl,
          autoSendPhotos = helixSettings.autoSendPhotos,
          healthMessage = null,
      )
    }
  }

  fun testHelixConnection(baseUrl: String) {
    val url = HelixSettings.normalize(baseUrl)
    _helix.update { it.copy(healthMessage = "Testing $url …") }
    viewModelScope.launch {
      val msg =
          HelixClient.health(url).fold({ "OK: $url is reachable" }, { "Failed: ${it.message ?: it}" })
      _helix.update { it.copy(healthMessage = msg) }
    }
  }

  // MARK: - Recording

  fun toggleRecording(requestRecordAudioPermission: suspend () -> Boolean) {
    if (_uiState.value.isRecording) {
      viewModelScope.launch { stopVideoRecording() }
    } else {
      startVideoRecording(requestRecordAudioPermission)
    }
  }

  fun startVideoRecording(requestRecordAudioPermission: suspend () -> Boolean) {
    if (!_uiState.value.isStreaming || _uiState.value.isRecording || _helix.value.isBusy) return
    viewModelScope.launch {
      // Request the mic permission only when sound-in-video is on; record video-only if it's off or
      // the user declines. The prompt appears in context on the first record with the mic on.
      val includeAudio = _uiState.value.includeAudioInStream && requestRecordAudioPermission()
      if (!_uiState.value.isStreaming || _uiState.value.isRecording) return@launch
      // If the user wanted sound but denied the mic, reflect it so the mic icon doesn't stay "on".
      if (_uiState.value.includeAudioInStream && !includeAudio) {
        _uiState.update { it.copy(includeAudioInStream = false) }
      }
      videoRecorder.setIncludeAudio(includeAudio)
      val audioEnabled = videoRecorder.startRecording(csdCollector.complete())
      // Glasses HFP audio may be unavailable even with the mic on; flip the icon off so it doesn't
      // imply audio is being captured.
      if (includeAudio && !audioEnabled) {
        _uiState.update { it.copy(includeAudioInStream = false) }
      }
    }
  }

  suspend fun stopVideoRecording() {
    if (!_uiState.value.isRecording) return
    // The writer starts on the first keyframe. If stop lands just before that frame, wait briefly
    // so even a quick recording finalizes to a file instead of being discarded.
    var waited = 0L
    while (!videoRecorder.hasStartedWriting.value && waited < KEYFRAME_WAIT_MAX_MS) {
      delay(KEYFRAME_WAIT_STEP_MS)
      waited += KEYFRAME_WAIT_STEP_MS
    }
    when (val result = videoRecorder.stopRecording()) {
      is RecordingResult.Completed ->
          _uiState.update { it.copy(activePreview = CapturePreview.Video(result.uri)) }
      RecordingResult.NoRecording ->
          wearablesViewModel.setRecentError(
              getApplication<Application>().getString(R.string.error_recording_too_short),
          )
      RecordingResult.Failed ->
          wearablesViewModel.setRecentError(
              getApplication<Application>().getString(R.string.error_recording_save_failed),
          )
    }
  }

  fun toggleMic() {
    if (!_uiState.value.isStreaming || _uiState.value.isRecording) return
    // This selects audio for the next recording. VideoRecorder prepares the HFP route only after
    // Record is tapped and microphone permission is granted; preview never opens the microphone.
    _uiState.update { it.copy(includeAudioInStream = !it.includeAudioInStream) }
  }

  // MARK: - Dismissers

  fun dismissCapturePreview() {
    val preview = _uiState.value.activePreview
    _uiState.update { it.copy(activePreview = null) }
    if (preview is CapturePreview.Video) {
      // The clip lives in the cache dir, exposed as a FileProvider content URI; delete through the
      // resolver so it resolves back to the real cache file (the URI's path is the provider
      // mapping,
      // not a filesystem path). Photos are held in memory — nothing on disk to clean up.
      viewModelScope.launch(Dispatchers.IO) {
        runCatching {
          getApplication<Application>().contentResolver.delete(preview.uri, null, null)
        }
            .onFailure { Log.w(TAG, "Failed to delete temp recording", it) }
      }
    }
  }

  // MARK: - Photo decoding

  private fun decodePhoto(photo: PhotoData): Bitmap? =
      when (photo) {
        is PhotoData.Bitmap -> photo.bitmap
        is PhotoData.HEIC -> decodeWithOrientation(photo.data)
      }

  // The glasses store orientation in an EXIF tag that BitmapFactory/ImageDecoder don't apply for
  // HEIC, so read TAG_ORIENTATION and rotate — otherwise the preview and shared image are sideways.
  private fun decodeWithOrientation(data: ByteBuffer): Bitmap? {
    val buffer = data.duplicate().apply { rewind() }
    val bytes = ByteArray(buffer.remaining())
    buffer.get(bytes)

    val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    if (bitmap == null || bitmap.width == 0 || bitmap.height == 0) {
      bitmap?.recycle()
      Log.e(TAG, "Failed to decode captured photo")
      return null
    }

    val matrix = exifOrientationMatrix(bytes)
    if (matrix.isIdentity) return bitmap

    // Rotating allocates a second full-size bitmap; recycle the source, and fall back to the
    // unrotated image if the device is too low on memory to make the copy.
    return try {
      Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true).also {
        bitmap.recycle()
      }
    } catch (e: OutOfMemoryError) {
      Log.e(TAG, "Failed to rotate captured photo", e)
      bitmap
    }
  }

  private fun exifOrientationMatrix(bytes: ByteArray): Matrix {
    val orientation =
        try {
          ByteArrayInputStream(bytes).use { input ->
            ExifInterface(input)
                .getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
          }
        } catch (e: IOException) {
          Log.w(TAG, "Failed to read EXIF orientation", e)
          ExifInterface.ORIENTATION_NORMAL
        }
    val matrix = Matrix()
    when (orientation) {
      ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.postScale(-1f, 1f)
      ExifInterface.ORIENTATION_ROTATE_180 -> matrix.postRotate(180f)
      ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.postScale(1f, -1f)
      ExifInterface.ORIENTATION_TRANSPOSE -> {
        matrix.postRotate(90f)
        matrix.postScale(-1f, 1f)
      }
      ExifInterface.ORIENTATION_ROTATE_90 -> matrix.postRotate(90f)
      ExifInterface.ORIENTATION_TRANSVERSE -> {
        matrix.postRotate(270f)
        matrix.postScale(-1f, 1f)
      }
      ExifInterface.ORIENTATION_ROTATE_270 -> matrix.postRotate(270f)
    }
    return matrix
  }

  // MARK: - Unregistration

  /**
   * Ends the session once the app is no longer registered. Unregistering does not stop a live
   * [DeviceSession] — the SDK leaves that to the app — and this view model is scoped to the
   * activity rather than the camera screen, so nothing else would tear the session down before the
   * next registration brought the screen back mid-stream.
   *
   * Stopping is enough on its own: it closes the attached capabilities, and the resulting terminal
   * session and stream states drive the existing collectors through [onStreamTerminated] and
   * [cleanupSession].
   */
  private fun handleUnregistered() {
    session?.stop()
  }

  override fun onCleared() {
    super.onCleared()
    askRelease?.complete(Unit)
    helixJob?.cancel()
    helixVoice.stop()
    dashboardVoiceJob.cancel()
    commandJob.cancel()
    helixTap.release()
    framePump.close()
    clearStreamResources()
    session?.stop()
    cleanupSession()
    audioInputHandler.cleanup()
    videoRecorder.close()
    recorderChannel.close()
  }

  class Factory(
      private val application: Application,
      private val wearablesViewModel: WearablesViewModel,
  ) : ViewModelProvider.Factory {
    override fun <T : ViewModel> create(modelClass: Class<T>): T {
      if (modelClass.isAssignableFrom(CameraViewModel::class.java)) {
        @Suppress("UNCHECKED_CAST")
        return CameraViewModel(application, wearablesViewModel) as T
      }
      throw IllegalArgumentException("Unknown ViewModel class")
    }
  }
}
