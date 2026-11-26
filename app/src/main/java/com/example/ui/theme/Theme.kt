package com.example.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val AtelierDarkColorScheme = darkColorScheme(
    primary = StudioViolet,
    onPrimary = OnStudioViolet,
    primaryContainer = StudioVioletContainer,
    onPrimaryContainer = OnStudioViolet,
    secondary = ChampagneGold,
    onSecondary = OnChampagne,
    secondaryContainer = ColorTokens.ChampagneContainer,
    onSecondaryContainer = ChampagneGold,
    tertiary = EmeraldMint,
    onTertiary = OnChampagne,
    background = ObsidianBg,
    onBackground = InkPrimary,
    surface = AtelierSurface,
    onSurface = InkPrimary,
    surfaceVariant = AtelierSurfaceElevated,
    onSurfaceVariant = InkSecondary,
    outline = AtelierSurfaceBorder,
    error = RoseError,
    onError = ObsidianBg,
)

private object ColorTokens {
    val ChampagneContainer = androidx.compose.ui.graphics.Color(0xFF2D2417)
}

@Composable
fun MyApplicationTheme(
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = AtelierDarkColorScheme,
        typography = Typography,
        content = content,
    )
}
