package com.example.studio

import android.app.Application
import android.content.Context
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.io.File

class StudioViewModel(application: Application) : AndroidViewModel(application) {

    private val engineManager = StudioEngineManager(application.applicationContext)
    private val prefs = application.getSharedPreferences("studio_session_prefs", Context.MODE_PRIVATE)

    private val _uiState = MutableStateFlow(StudioUiState())
    val uiState: StateFlow<StudioUiState> = _uiState.asStateFlow()

    private val _toastEvents = MutableSharedFlow<String>(extraBufferCapacity = 4)
    val toastEvents: SharedFlow<String> = _toastEvents.asSharedFlow()

    init {
        restorePersistedSession()
        refreshEnvironmentStatus()
    }

    private fun restorePersistedSession() {
        val modelPath = prefs.getString(KEY_MODEL_PATH, null)
        val modelName = prefs.getString(KEY_MODEL_NAME, null)
        val restoredModel = if (!modelPath.isNullOrBlank() && !modelName.isNullOrBlank()) {
            val file = File(modelPath)
            if (file.exists() && file.isFile) {
                LoadedModelInfo(
                    fileName = modelName,
                    localPath = file.absolutePath,
                    sizeBytes = file.length(),
                )
            } else null
        } else null

        val realPath = prefs.getString(KEY_REAL_IMAGE_PATH, null)
        val restoredReal = realPath?.let { File(it) }?.takeIf { it.exists() && it.isFile }

        val stylePath = prefs.getString(KEY_STYLE_IMAGE_PATH, null)
        val restoredStyle = stylePath?.let { File(it) }?.takeIf { it.exists() && it.isFile }

        val restoredPrompt = prefs.getString(KEY_EDIT_PROMPT, "") ?: ""

        _uiState.update {
            it.copy(
                loadedModel = restoredModel,
                realImageFile = restoredReal,
                styleImageFile = restoredStyle,
                editPrompt = restoredPrompt,
            )
        }
    }

    fun refreshEnvironmentStatus() {
        val binPath = engineManager.findEngineBinary()
        val savedStyles = engineManager.listSavedStyles()
        _uiState.update {
            it.copy(
                isEngineBinaryPresent = binPath != null,
                engineBinaryPath = binPath,
                downloadedStyles = savedStyles,
            )
        }
    }

    fun onModeSelected(mode: GenerationMode) {
        _uiState.update { it.copy(generationMode = mode) }
    }

    fun onAspectRatioSelected(aspectRatio: AspectRatioOption) {
        _uiState.update { it.copy(aspectRatio = aspectRatio) }
    }

    fun onModelUriPicked(uri: Uri) {
        viewModelScope.launch {
            _uiState.update {
                it.copy(
                    isImportingModel = true,
                    modelImportProgress = 0f,
                    statusBannerMessage = null,
                )
            }
            val result = engineManager.importModelFromUri(uri) { progress ->
                _uiState.update { it.copy(modelImportProgress = progress) }
            }
            result.onSuccess { info ->
                prefs.edit()
                    .putString(KEY_MODEL_PATH, info.localPath)
                    .putString(KEY_MODEL_NAME, info.fileName)
                    .apply()
                _uiState.update {
                    it.copy(
                        loadedModel = info,
                        isImportingModel = false,
                        modelImportProgress = 1f,
                    )
                }
                _toastEvents.tryEmit("Model loaded: ${info.fileName} (${info.formattedSize})")
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isImportingModel = false,
                        modelImportProgress = 0f,
                        statusBannerMessage = err.message ?: "Failed to load .gguf model.",
                    )
                }
                _toastEvents.tryEmit(err.message ?: "Failed to load .gguf model.")
            }
        }
    }

    fun onRealImagePicked(uri: Uri) {
        viewModelScope.launch {
            engineManager.importImageFromUri(uri, "real")
                .onSuccess { file ->
                    prefs.edit().putString(KEY_REAL_IMAGE_PATH, file.absolutePath).apply()
                    _uiState.update { it.copy(realImageFile = file) }
                }
                .onFailure { err ->
                    _toastEvents.tryEmit(err.message ?: "Could not load real image.")
                }
        }
    }

    fun clearRealImage() {
        prefs.edit().remove(KEY_REAL_IMAGE_PATH).apply()
        _uiState.update { it.copy(realImageFile = null) }
    }

    fun onStyleImagePicked(uri: Uri) {
        viewModelScope.launch {
            engineManager.importImageFromUri(uri, "style")
                .onSuccess { file ->
                    prefs.edit().putString(KEY_STYLE_IMAGE_PATH, file.absolutePath).apply()
                    _uiState.update { it.copy(styleImageFile = file) }
                }
                .onFailure { err ->
                    _toastEvents.tryEmit(err.message ?: "Could not load style / dress image.")
                }
        }
    }

    fun clearStyleImage() {
        prefs.edit().remove(KEY_STYLE_IMAGE_PATH).apply()
        _uiState.update { it.copy(styleImageFile = null) }
    }

    fun selectSavedStyle(file: File) {
        prefs.edit().putString(KEY_STYLE_IMAGE_PATH, file.absolutePath).apply()
        _uiState.update { it.copy(styleImageFile = file) }
        _toastEvents.tryEmit("Loaded dress/style: ${file.name}")
    }

    fun onEditPromptChanged(value: String) {
        prefs.edit().putString(KEY_EDIT_PROMPT, value).apply()
        _uiState.update { it.copy(editPrompt = value) }
    }

    fun onStyleUrlChanged(value: String) {
        _uiState.update { it.copy(styleUrlInput = value) }
    }

    fun fetchStyleFromInternet() {
        val url = _uiState.value.styleUrlInput.trim()
        if (url.isBlank()) {
            _toastEvents.tryEmit("Paste an image URL first.")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isDownloadingStyle = true, statusBannerMessage = null) }
            engineManager.downloadStyleImage(url)
                .onSuccess { savedFile ->
                    val styles = engineManager.listSavedStyles()
                    prefs.edit().putString(KEY_STYLE_IMAGE_PATH, savedFile.absolutePath).apply()
                    _uiState.update {
                        it.copy(
                            isDownloadingStyle = false,
                            styleImageFile = savedFile,
                            downloadedStyles = styles,
                        )
                    }
                    _toastEvents.tryEmit("Style downloaded & loaded into Style / Dress box.")
                }
                .onFailure { err ->
                    _uiState.update {
                        it.copy(
                            isDownloadingStyle = false,
                            statusBannerMessage = err.message ?: "Download failed.",
                        )
                    }
                    _toastEvents.tryEmit(err.message ?: "Failed to download style image.")
                }
        }
    }

    fun generateOffline() {
        val state = _uiState.value
        val model = state.loadedModel
        if (model == null) {
            _toastEvents.tryEmit("Load a local .gguf model first (e.g., Dress_Editor_Mobile_Q4_0.gguf).")
            return
        }

        val mode = state.generationMode
        if (mode == GenerationMode.IMG2IMG) {
            val realFile = state.realImageFile
            if (realFile == null || !realFile.exists()) {
                _toastEvents.tryEmit("Upload a Real Image on the left first.")
                return
            }
            if (state.editPrompt.isBlank() && state.styleImageFile == null) {
                _toastEvents.tryEmit("Enter an Edit / Dress Prompt or upload a Style / Dress Image.")
                return
            }
        } else {
            if (state.editPrompt.isBlank()) {
                _toastEvents.tryEmit("Enter a Text-to-Image prompt first.")
                return
            }
        }

        viewModelScope.launch {
            val startTime = System.currentTimeMillis()
            _uiState.update {
                it.copy(
                    generationState = GenerationState.Running(
                        progress = 0.05f,
                        statusMessage = "Preparing ${mode.label} offline inference...",
                    ),
                    statusBannerMessage = null,
                )
            }

            engineManager.runOfflineInference(
                mode = mode,
                modelPath = model.localPath,
                realImagePath = state.realImageFile?.absolutePath,
                styleImagePath = if (mode == GenerationMode.IMG2IMG) state.styleImageFile?.absolutePath else null,
                prompt = state.editPrompt,
                aspectRatio = state.aspectRatio,
            ) { progress, msg ->
                _uiState.update {
                    it.copy(generationState = GenerationState.Running(progress, msg))
                }
            }.onSuccess { outFile ->
                val elapsed = (System.currentTimeMillis() - startTime) / 1000.0
                _uiState.update {
                    it.copy(
                        generationState = GenerationState.Success(outFile, mode, elapsed),
                    )
                }
                _toastEvents.tryEmit("Generated offline in ${String.format("%.1fs", elapsed)}")
            }.onFailure { err ->
                val msg = err.message ?: "Offline inference error."
                _uiState.update {
                    it.copy(generationState = GenerationState.Error(msg))
                }
                _toastEvents.tryEmit(msg)
            }
        }
    }

    fun exportGeneratedImage() {
        val successState = _uiState.value.generationState as? GenerationState.Success
        if (successState == null) {
            _toastEvents.tryEmit("Generate an image first before saving.")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isExporting = true) }
            engineManager.exportToGalleryAndDownloads(successState.outputFile)
                .onSuccess { paths ->
                    _uiState.update {
                        it.copy(
                            isExporting = false,
                            lastExportPaths = paths,
                        )
                    }
                    _toastEvents.tryEmit("Saved PNG to:\n$paths")
                }
                .onFailure { err ->
                    _uiState.update { it.copy(isExporting = false) }
                    _toastEvents.tryEmit(err.message ?: "Export failed.")
                }
        }
    }

    private companion object {
        const val KEY_MODEL_PATH = "model_path"
        const val KEY_MODEL_NAME = "model_name"
        const val KEY_REAL_IMAGE_PATH = "real_image_path"
        const val KEY_STYLE_IMAGE_PATH = "style_image_path"
        const val KEY_EDIT_PROMPT = "edit_prompt"
    }
}
