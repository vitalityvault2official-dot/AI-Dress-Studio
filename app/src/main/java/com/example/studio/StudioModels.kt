package com.example.studio

import java.io.File

enum class GenerationMode(val label: String) {
    IMG2IMG("Image to Image"),
    TXT2IMG("Text to Image"),
}

enum class AspectRatioOption(
    val label: String,
    val width: Int,
    val height: Int,
) {
    SQUARE_1_1("1:1", 512, 512),
    PORTRAIT_3_4("3:4", 576, 768),
    TALL_9_16("9:16", 576, 1024),
}

data class LoadedModelInfo(
    val fileName: String,
    val localPath: String,
    val sizeBytes: Long,
) {
    val formattedSize: String
        get() {
            val gb = sizeBytes / (1024.0 * 1024.0 * 1024.0)
            return if (gb >= 0.1) {
                String.format(java.util.Locale.US, "%.2f GB", gb)
            } else {
                val mb = sizeBytes / (1024.0 * 1024.0)
                String.format(java.util.Locale.US, "%.1f MB", mb)
            }
        }
}

sealed interface GenerationState {
    data object Idle : GenerationState
    data class Running(val progress: Float, val statusMessage: String) : GenerationState
    data class Success(
        val outputFile: File,
        val mode: GenerationMode,
        val durationSeconds: Double,
    ) : GenerationState
    data class Error(val message: String) : GenerationState
}

data class StudioUiState(
    val generationMode: GenerationMode = GenerationMode.IMG2IMG,
    val aspectRatio: AspectRatioOption = AspectRatioOption.SQUARE_1_1,
    val loadedModel: LoadedModelInfo? = null,
    val isImportingModel: Boolean = false,
    val modelImportProgress: Float = 0f,
    val realImageFile: File? = null,
    val styleImageFile: File? = null,
    val editPrompt: String = "",
    val styleUrlInput: String = "",
    val isDownloadingStyle: Boolean = false,
    val downloadedStyles: List<File> = emptyList(),
    val generationState: GenerationState = GenerationState.Idle,
    val isEngineBinaryPresent: Boolean = false,
    val engineBinaryPath: String? = null,
    val isExporting: Boolean = false,
    val lastExportPaths: String? = null,
    val statusBannerMessage: String? = null,
)
