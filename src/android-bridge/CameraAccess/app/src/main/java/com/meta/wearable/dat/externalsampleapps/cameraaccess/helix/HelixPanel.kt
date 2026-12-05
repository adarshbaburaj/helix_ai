/*
 * Helix bridge UI: hold-to-ask button, answer card, server settings dialog.
 */

package com.meta.wearable.dat.externalsampleapps.cameraaccess.helix

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Replay
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val HelixAccent = Color(0xFF2E7DFF)

/** "Hold to ask Helix" pill plus a settings gear. Press and hold to talk; release to send. */
@Composable
fun HelixAskRow(
    state: HelixUiState,
    enabled: Boolean,
    onPress: () -> Unit,
    onRelease: () -> Unit,
    onOpenSettings: () -> Unit,
    modifier: Modifier = Modifier,
) {
  val currentPress by rememberUpdatedState(onPress)
  val currentRelease by rememberUpdatedState(onRelease)
  val listening = state.phase == HelixPhase.LISTENING
  val thinking = state.phase == HelixPhase.THINKING
  val active = enabled && !thinking
  Row(
      modifier = modifier.fillMaxWidth(),
      horizontalArrangement = Arrangement.spacedBy(10.dp),
      verticalAlignment = Alignment.CenterVertically,
  ) {
    Row(
        modifier =
            Modifier.weight(1f)
                .height(54.dp)
                .clip(RoundedCornerShape(27.dp))
                .background(
                    when {
                      listening -> Color(0xFFE53935)
                      active -> HelixAccent
                      else -> Color.White.copy(alpha = 0.12f)
                    })
                .testTag("helix_ask_button")
                .pointerInput(active) {
                  if (!active) return@pointerInput
                  detectTapGestures(
                      onPress = {
                        currentPress()
                        tryAwaitRelease()
                        currentRelease()
                      })
                },
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
      if (thinking) {
        CircularProgressIndicator(
            modifier = Modifier.size(20.dp), color = Color.White, strokeWidth = 2.dp)
      } else {
        Icon(Icons.Filled.Mic, contentDescription = null, tint = Color.White)
      }
      Spacer(Modifier.size(8.dp))
      Text(
          text =
              when {
                listening && state.micActive -> "Listening… release to send"
                listening -> "Taking photo… (mic unavailable)"
                thinking -> "Helix is thinking…"
                enabled -> "Hold to ask Helix"
                else -> "Start Preview to ask Helix"
              },
          color = Color.White.copy(alpha = if (active || listening) 1f else 0.5f),
          fontWeight = FontWeight.SemiBold,
          fontSize = 15.sp,
      )
    }
    Box(
        modifier =
            Modifier.size(50.dp)
                .clip(CircleShape)
                .background(Color.White.copy(alpha = 0.18f))
                .clickable(onClick = onOpenSettings)
                .testTag("helix_settings_button"),
        contentAlignment = Alignment.Center,
    ) {
      Icon(Icons.Filled.Settings, contentDescription = "Helix settings", tint = Color.White)
    }
  }
}

/** Photo thumbnail, transcript, answer with sources and confidence, replay/close. */
@Composable
fun HelixAnswerCard(
    state: HelixUiState,
    onReplay: () -> Unit,
    onDismiss: () -> Unit,
    onPhotoClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
  if (state.phase == HelixPhase.IDLE || state.phase == HelixPhase.LISTENING) return
  Column(
      modifier =
          modifier
              .fillMaxWidth()
              .padding(horizontal = 16.dp)
              .clip(RoundedCornerShape(18.dp))
              .background(Color(0xE6111418))
              .padding(14.dp)
              .testTag("helix_answer_card"),
      verticalArrangement = Arrangement.spacedBy(8.dp),
  ) {
    Row(verticalAlignment = Alignment.CenterVertically) {
      state.photo?.let { bmp ->
        Image(
            bitmap = bmp.asImageBitmap(),
            contentDescription = "Photo sent to Helix",
            contentScale = ContentScale.Crop,
            modifier =
                Modifier.size(56.dp).clip(RoundedCornerShape(10.dp)).clickable(onClick = onPhotoClick),
        )
        Spacer(Modifier.size(10.dp))
      }
      Column(Modifier.weight(1f)) {
        Text("Helix", color = HelixAccent, fontWeight = FontWeight.Bold, fontSize = 15.sp)
        val sub =
            when (state.phase) {
              HelixPhase.THINKING -> "Thinking…"
              HelixPhase.FAILED -> "Something went wrong"
              else ->
                  listOfNotNull(
                          state.answer?.confidenceLabel?.ifBlank { null },
                          state.answer?.totalSeconds?.let { "%.1f s".format(it) },
                      )
                      .joinToString(" · ")
            }
        Text(sub, color = Color.White.copy(alpha = 0.7f), fontSize = 12.sp)
      }
      if (state.phase == HelixPhase.ANSWERED && state.answer?.voiceUrl != null) {
        Icon(
            Icons.Filled.Replay,
            contentDescription = "Replay answer",
            tint = Color.White,
            modifier = Modifier.size(28.dp).clickable(onClick = onReplay).padding(2.dp),
        )
        Spacer(Modifier.size(12.dp))
      }
      if (state.phase != HelixPhase.THINKING) {
        Icon(
            Icons.Filled.Close,
            contentDescription = "Close",
            tint = Color.White,
            modifier = Modifier.size(28.dp).clickable(onClick = onDismiss).padding(2.dp),
        )
      }
    }
    when (state.phase) {
      HelixPhase.THINKING ->
          Row(verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(
                modifier = Modifier.size(18.dp), color = HelixAccent, strokeWidth = 2.dp)
            Spacer(Modifier.size(8.dp))
            Text("Reading the photo and searching the documents…", color = Color.White, fontSize = 14.sp)
          }
      HelixPhase.FAILED ->
          Text(state.error ?: "Unknown error", color = Color(0xFFFF8A80), fontSize = 14.sp)
      else -> {
        val a = state.answer ?: return@Column
        Column(
            modifier = Modifier.heightIn(max = 280.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
          a.transcript?.let {
            Text("You asked: “$it”", color = Color.White.copy(alpha = 0.7f), fontSize = 13.sp)
          }
          Text(a.text, color = Color.White, fontSize = 15.sp, lineHeight = 21.sp)
          a.voiceError?.let {
            Text("Voice unavailable: $it", color = Color(0xFFFFCC80), fontSize = 12.sp)
          }
        }
      }
    }
  }
}

@Composable
fun HelixSettingsDialog(
    state: HelixUiState,
    onSave: (baseUrl: String, autoSend: Boolean) -> Unit,
    onTest: (baseUrl: String) -> Unit,
    onDismiss: () -> Unit,
) {
  var url by remember { mutableStateOf(state.baseUrl) }
  var autoSend by remember { mutableStateOf(state.autoSendPhotos) }
  AlertDialog(
      onDismissRequest = onDismiss,
      title = { Text("Helix server") },
      text = {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
          OutlinedTextField(
              value = url,
              onValueChange = { url = it },
              label = { Text("Mac address (IP or URL)") },
              singleLine = true,
              keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
              modifier = Modifier.fillMaxWidth().testTag("helix_url_field"),
          )
          Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Send every captured photo to Helix", modifier = Modifier.weight(1f))
            Switch(checked = autoSend, onCheckedChange = { autoSend = it })
          }
          TextButton(onClick = { onTest(url) }) { Text("Test connection") }
          state.healthMessage?.let { Text(it, fontSize = 13.sp) }
        }
      },
      confirmButton = { TextButton(onClick = { onSave(url, autoSend) }) { Text("Save") } },
      dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
  )
}
