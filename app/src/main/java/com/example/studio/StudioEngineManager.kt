package com.example.studio

import android.content.ContentResolver
import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.TimeUnit

class StudioEngineManager(private val context: Context) {

    private val httpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    private val modelsDir: File = File(context.filesDir, "models").apply { mkdirs() }
    private val inputsDir: File = File(context.filesDir, "inputs").apply { mkdirs() }
    private val stylesDir: File = File(context.filesDir, "styles").apply { mkdirs() }
    private val outputsDir: File = File(context.filesDir, "outputs").apply { mkdirs() }
    private val localBinDir: File = File(context.filesDir, "bin").apply { mkdirs() }

    fun findEngineBinary(): String? {
        val candidates = listOf(
            File(context.applicationInfo.nativeLibraryDir, "libsd_arm64.so"),
            File(localBinDir, "libsd_arm64.so"),
        )
        return candidates.firstOrNull { it.exists() && it.isFile }?.absolutePath
    }

    fun listSavedStyles(): List<File> {
        return stylesDir.listFiles()
            ?.filter { it.isFile && it.length() > 0L }
            ?.sortedByDescending { it.lastModified() }
            ?: emptyList()
    }

    suspend fun importModelFromUri(
        uri: Uri,
        onProgress: (Float) -> Unit,
    ): Result<LoadedModelInfo> = withContext(Dispatchers.IO) {
        runCatching {
            val resolver = context.contentResolver
            val (displayName, reportedSize) = queryDisplayNameAndSize(resolver, uri)
            require(displayName.lowercase().endsWith(".gguf")) {
                "Selected file \"$displayName\" is not a .gguf model file."
            }

            val sanitized = displayName.replace(Regex("[^a-zA-Z0-9._-]"), "_")
            val destFile = File(modelsDir, sanitized)

            resolver.openInputStream(uri)?.use { input ->
                FileOutputStream(destFile).use { output ->
                    val buffer = ByteArray(4 * 1024 * 1024)
                    var totalCopied = 0L
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        output.write(buffer, 0, read)
                        totalCopied += read
                        if (reportedSize > 0L) {
                            onProgress((totalCopied.toFloat() / reportedSize.toFloat()).coerceIn(0f, 1f))
                        }
                    }
                    output.flush()
                }
            } ?: error("Cannot open input stream for selected .gguf file.")

            LoadedModelInfo(
                fileName = displayName,
                localPath = destFile.absolutePath,
                sizeBytes = destFile.length(),
            )
        }
    }

    suspend fun importImageFromUri(uri: Uri, prefix: String): Result<File> =
        withContext(Dispatchers.IO) {
            runCatching {
                val resolver = context.contentResolver
                val (displayName, _) = queryDisplayNameAndSize(resolver, uri)
                val ext = displayName.substringAfterLast('.', "png")
                    .lowercase()
                    .takeIf { it in setOf("png", "jpg", "jpeg", "webp") } ?: "png"
                val destFile = File(inputsDir, "${prefix}_${System.currentTimeMillis()}.$ext")
                resolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(destFile).use { output ->
                        input.copyTo(output, bufferSize = 256 * 1024)
                    }
                } ?: error("Unable to read selected image.")
                destFile
            }
        }

    suspend fun downloadStyleImage(rawUrl: String): Result<File> =
        withContext(Dispatchers.IO) {
            runCatching {
                val trimmed = rawUrl.trim()
                require(trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
                    "URL must start with http:// or https://"
                }
                val request = Request.Builder()
                    .url(trimmed)
                    .header("User-Agent", "AIStyleDressStudio/1.0")
                    .build()

                val response = httpClient.newCall(request).execute()
                response.use { res ->
                    if (!res.isSuccessful) {
                        error("HTTP ${res.code}: unable to download image.")
                    }
                    val bytes = res.body?.bytes() ?: error("Empty response body.")
                    val decoded = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                        ?: error("Downloaded data is not a valid image.")
                    decoded.recycle()

                    val fileName = "style_${System.currentTimeMillis()}.png"
                    val outFile = File(stylesDir, fileName)
                    FileOutputStream(outFile).use { fos ->
                        val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                        bmp.compress(Bitmap.CompressFormat.PNG, 100, fos)
                        bmp.recycle()
                    }
                    outFile
                }
            }
        }

    private fun prepareResizedImage(sourcePath: String, maxDim: Int = 512): String {
        val srcFile = File(sourcePath)
        val bmp = BitmapFactory.decodeFile(srcFile.absolutePath) ?: return sourcePath
        val resized = Bitmap.createScaledBitmap(bmp, maxDim, maxDim, true)
        if (resized != bmp) bmp.recycle()
        val outFile = File(inputsDir, "norm_${System.currentTimeMillis()}.png")
        FileOutputStream(outFile).use { fos ->
            resized.compress(Bitmap.CompressFormat.PNG, 95, fos)
        }
        resized.recycle()
        return outFile.absolutePath
    }

    suspend fun runOfflineInference(
        mode: GenerationMode,
        modelPath: String,
        realImagePath: String?,
        styleImagePath: String?,
        prompt: String,
        aspectRatio: AspectRatioOption,
        onProgress: (Float, String) -> Unit,
    ): Result<File> = withContext(Dispatchers.IO) {
        runCatching {
            val binaryPath = findEngineBinary()
                ?: error(
                    "Native binary libsd_arm64.so is not installed in nativeLibraryDir or files/bin/. " +
                        "Bundle your compiled stable-diffusion.cpp arm64-v8a binary as jniLibs/arm64-v8a/libsd_arm64.so."
                )

            val binFile = File(binaryPath)
            if (!binFile.canExecute()) {
                binFile.setExecutable(true)
            }

            val prefix = if (mode == GenerationMode.IMG2IMG) "img2img" else "txt2img"
            val outputFile = File(outputsDir, "${prefix}_${System.currentTimeMillis()}.png")
            val cpuThreads = Runtime.getRuntime().availableProcessors().coerceIn(2, 6).toString()

            val command = if (mode == GenerationMode.IMG2IMG) {
                require(!realImagePath.isNullOrBlank() && File(realImagePath).exists()) {
                    "Real Image file is required for Image-to-Image mode."
                }
                val safeInputPath = prepareResizedImage(realImagePath, 512)
                mutableListOf(
                    binaryPath,
                    "-M", "img_gen",
                    "-m", modelPath,
                    "-i", safeInputPath,
                    "-p", prompt.ifBlank { "wearing the exact fashion outfit, realistic fabric folds, studio lighting, photorealistic" },
                    "--strength", "0.62",
                    "--steps", "12",
                    "--cfg-scale", "6.5",
                    "-W", "512",
                    "-H", "512",
                    "--vae-tiling",
                    "--clip-on-cpu",
                    "-t", cpuThreads,
                    "-o", outputFile.absolutePath,
                )
            } else {
                mutableListOf(
                    binaryPath,
                    "-M", "img_gen",
                    "-m", modelPath,
                    "-p", prompt.ifBlank { "fashion model wearing designer dress, photorealistic, high detail" },
                    "-W", "512",
                    "-H", "512",
                    "--steps", "12",
                    "--cfg-scale", "6.5",
                    "--vae-tiling",
                    "--clip-on-cpu",
                    "-t", cpuThreads,
                    "-o", outputFile.absolutePath,
                )
            }

            onProgress(0.08f, "Launching offline GGUF engine (${mode.label})...")
            val process = ProcessBuilder(command)
                .redirectErrorStream(true)
                .start()

            val logTail = ArrayDeque<String>()
            val stepRegex = Regex("(\\d+)\\s*/\\s*(\\d+)")
            process.inputStream.bufferedReader().useLines { lines ->
                lines.forEach { line ->
                    if (line.isNotBlank()) {
                        if (logTail.size >= 6) logTail.removeFirst()
                        logTail.addLast(line.trim())
                    }
                    val match = stepRegex.find(line)
                    if (match != null) {
                        val current = match.groupValues[1].toFloatOrNull() ?: 0f
                        val total = (match.groupValues[2].toFloatOrNull() ?: 1f).coerceAtLeast(1f)
                        onProgress((current / total).coerceIn(0.1f, 0.98f), line.take(80))
                    } else if (line.isNotBlank()) {
                        onProgress(0.15f, line.take(80))
                    }
                }
            }

            val exitCode = process.waitFor()
            if (exitCode != 0 || !outputFile.exists() || outputFile.length() == 0L) {
                val detail = logTail.joinToString(" | ").ifBlank { "No stderr output" }
                error("Engine exited ($exitCode): $detail")
            }
            outputFile
        }
    }

    suspend fun exportToGalleryAndDownloads(sourceFile: File): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                require(sourceFile.exists()) { "Generated image file not found." }
                val bitmap = BitmapFactory.decodeFile(sourceFile.absolutePath)
                    ?: error("Unable to decode generated image.")

                val fileName = "AI_Style_Studio_${System.currentTimeMillis()}.png"
                val savedLocations = mutableListOf<String>()

                try {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        val resolver = context.contentResolver

                        val dlValues = ContentValues().apply {
                            put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                            put(MediaStore.Downloads.MIME_TYPE, "image/png")
                            put(
                                MediaStore.Downloads.RELATIVE_PATH,
                                "${Environment.DIRECTORY_DOWNLOADS}/AI_Style_Studio",
                            )
                        }
                        resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, dlValues)?.let { uri ->
                            resolver.openOutputStream(uri)?.use { out ->
                                bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
                            }
                            savedLocations.add("/storage/emulated/0/Download/AI_Style_Studio/$fileName")
                        }

                        val picValues = ContentValues().apply {
                            put(MediaStore.Images.Media.DISPLAY_NAME, fileName)
                            put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                            put(
                                MediaStore.Images.Media.RELATIVE_PATH,
                                "${Environment.DIRECTORY_PICTURES}/AI_Style_Studio",
                            )
                        }
                        resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, picValues)?.let { uri ->
                            resolver.openOutputStream(uri)?.use { out ->
                                bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
                            }
                            savedLocations.add("/storage/emulated/0/Pictures/AI_Style_Studio/$fileName")
                        }
                    } else {
                        @Suppress("DEPRECATION")
                        val dlDir = File(
                            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                            "AI_Style_Studio",
                        ).apply { mkdirs() }

                        @Suppress("DEPRECATION")
                        val picDir = File(
                            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES),
                            "AI_Style_Studio",
                        ).apply { mkdirs() }

                        val dlFile = File(dlDir, fileName)
                        val picFile = File(picDir, fileName)

                        FileOutputStream(dlFile).use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
                        FileOutputStream(picFile).use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }

                        MediaScannerConnection.scanFile(
                            context,
                            arrayOf(dlFile.absolutePath, picFile.absolutePath),
                            arrayOf("image/png", "image/png"),
                            null,
                        )
                        savedLocations.add(dlFile.absolutePath)
                        savedLocations.add(picFile.absolutePath)
                    }
                } finally {
                    bitmap.recycle()
                }

                if (savedLocations.isEmpty()) {
                    error("MediaStore returned null output URI.")
                }
                savedLocations.joinToString("\n")
            }
        }

    private fun queryDisplayNameAndSize(
        resolver: ContentResolver,
        uri: Uri,
    ): Pair<String, Long> {
        var name = "selected_file"
        var size = -1L
        resolver.query(uri, null, null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val nameIndex = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val sizeIndex = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (nameIndex >= 0) {
                    name = cursor.getString(nameIndex) ?: name
                }
                if (sizeIndex >= 0 && !cursor.isNull(sizeIndex)) {
                    size = cursor.getLong(sizeIndex)
                }
            }
        }
        return name to size
    }
}
