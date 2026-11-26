package com.example.studio

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.GenericShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Compare
import androidx.compose.material.icons.rounded.SwapHoriz
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.example.R
import java.io.File
import kotlin.math.roundToInt

@Composable
fun BeforeAfterSlider(
    beforeFile: File?,
    afterFile: File?,
    modifier: Modifier = Modifier,
) {
    var splitRatio by remember { mutableFloatStateOf(0.5f) }
    val goldColor = MaterialTheme.colorScheme.secondary
    val surfaceBg = MaterialTheme.colorScheme.surfaceVariant
    val borderColor = MaterialTheme.colorScheme.outline

    BoxWithConstraints(
        modifier = modifier
            .fillMaxWidth()
            .height(310.dp)
            .clip(RoundedCornerShape(16.dp))
            .background(surfaceBg)
            .border(1.dp, borderColor, RoundedCornerShape(16.dp))
            .testTag("before_after_slider"),
    ) {
        val widthPx = with(LocalDensity.current) { maxWidth.toPx() }.coerceAtLeast(1f)

        if (beforeFile == null && afterFile == null) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Icon(
                    imageVector = Icons.Rounded.Compare,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.secondary.copy(alpha = 0.7f),
                    modifier = Modifier.size(40.dp),
                )
                Spacer(modifier = Modifier.height(10.dp))
                Text(
                    text = stringResource(R.string.comparison_empty),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
            }
        } else {
            val interactiveModifier = Modifier
                .fillMaxSize()
                .pointerInput(widthPx) {
                    detectTapGestures { offset ->
                        splitRatio = (offset.x / widthPx).coerceIn(0.06f, 0.94f)
                    }
                }
                .pointerInput(widthPx) {
                    detectHorizontalDragGestures { change, _ ->
                        change.consume()
                        splitRatio = (change.position.x / widthPx).coerceIn(0.06f, 0.94f)
                    }
                }

            Box(modifier = interactiveModifier) {
                // Base Layer: BEFORE (Original Real Image)
                if (beforeFile != null) {
                    AsyncImage(
                        model = beforeFile,
                        contentDescription = stringResource(R.string.comparison_before),
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                }

                // Clipped Layer: AFTER (Generated Image) on right side of splitRatio
                if (afterFile != null) {
                    val rightClipShape = GenericShape { size, _ ->
                        val leftEdge = size.width * splitRatio
                        addRect(Rect(left = leftEdge, top = 0f, right = size.width, bottom = size.height))
                    }
                    AsyncImage(
                        model = afterFile,
                        contentDescription = stringResource(R.string.comparison_after),
                        contentScale = ContentScale.Crop,
                        modifier = Modifier
                            .fillMaxSize()
                            .clip(rightClipShape),
                    )
                }

                // Divider line & handle when both or after image are present
                if (beforeFile != null && afterFile != null) {
                    Canvas(modifier = Modifier.fillMaxSize()) {
                        val x = size.width * splitRatio
                        drawLine(
                            color = goldColor,
                            start = Offset(x, 0f),
                            end = Offset(x, size.height),
                            strokeWidth = 2.5.dp.toPx(),
                        )
                    }

                    val handleSizePx = with(LocalDensity.current) { 38.dp.toPx() }
                    Box(
                        modifier = Modifier
                            .offset {
                                IntOffset(
                                    x = ((widthPx * splitRatio) - handleSizePx / 2f).roundToInt(),
                                    y = 0,
                                )
                            }
                            .align(Alignment.CenterStart)
                            .size(38.dp)
                            .clip(CircleShape)
                            .background(Color(0xFF14131E))
                            .border(2.dp, goldColor, CircleShape),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.SwapHoriz,
                            contentDescription = "Drag comparison slider",
                            tint = goldColor,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                }

                // Corner Labels
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(12.dp)
                        .align(Alignment.TopCenter),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    ComparisonBadge(
                        text = stringResource(R.string.comparison_before),
                        accent = MaterialTheme.colorScheme.onSurface,
                    )
                    if (afterFile != null) {
                        ComparisonBadge(
                            text = stringResource(R.string.comparison_after),
                            accent = goldColor,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ComparisonBadge(
    text: String,
    accent: Color,
) {
    Surface(
        shape = RoundedCornerShape(8.dp),
        color = Color(0xBB0B0B11),
        border = androidx.compose.foundation.BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            color = accent,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}
