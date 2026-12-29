package fr.berliat.hskwidget.core

import android.graphics.BitmapFactory
import co.touchlab.kermit.Logger

import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.Text
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.TextRecognizer
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import io.github.vinceglb.filekit.PlatformFile
import io.github.vinceglb.filekit.path

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

import androidx.core.net.toUri

actual class HSKOCR actual constructor() {
    actual fun init() {}

    actual suspend fun process(imagePath: PlatformFile,
                               successCallback: (List<OcrLine>?) -> Unit,
                               failureCallBack: (Exception) -> Unit) {
        withContext(Dispatchers.Default) {
            try {
                Logger.d(tag = TAG, messageString = "recognizeText starting for path: ${imagePath.path}")
                val uri = imagePath.path.toUri()
                val image = if (uri.scheme != null) {
                    Logger.d(tag = TAG, messageString = "Loading image from URI: $uri")
                    InputImage.fromFilePath(ExpectedUtils.context, uri)
                } else {
                    Logger.d(tag = TAG, messageString = "Loading image from file path: ${imagePath.path}")
                    val bitmap = BitmapFactory.decodeFile(imagePath.path)
                    InputImage.fromBitmap(bitmap, 0)
                }
                Logger.d(tag = TAG, messageString = "recognizeText image loaded successfully")

                val options = ChineseTextRecognizerOptions.Builder()
                    .build()

                val recognizer: TextRecognizer = TextRecognition.getClient(options)

                Logger.d(tag = TAG, messageString = "Starting ML Kit text recognition")
                recognizer.process(image)
                    .addOnSuccessListener({ text ->
                        Logger.d(tag = TAG, messageString = "ML Kit success: found ${text.textBlocks.size} blocks")
                        googleTextToString(text, successCallback)
                    })
                    .addOnFailureListener(failureCallBack)
            } catch (e: Exception) {
                failureCallBack.invoke(e)
            }
        }
    }

    private fun googleTextToString(text: Text, callBack: (List<OcrLine>?) -> Unit) {
        Logger.d(tag = TAG, messageString = "processTextRecognitionResult")
        val blocks: List<Text.TextBlock> = text.textBlocks
        if (blocks.isEmpty()) {
            callBack(null)
            return
        }

        // Build platform-neutral lines/elements (with bounding boxes) so the pinyin
        // stripper (run by the ReaderViewModel) can use spatial evidence.
        val ocrLines = blocks.flatMap { block -> block.lines }.map { line ->
            OcrLine(line.elements.map { element ->
                val rect = element.boundingBox
                OcrElement(
                    text = element.text,
                    box = rect?.let {
                        OcrBox(
                            left = it.left.toFloat(),
                            top = it.top.toFloat(),
                            right = it.right.toFloat(),
                            bottom = it.bottom.toFloat()
                        )
                    }
                )
            })
        }

        Logger.i(tag = TAG, messageString = "Text recognition extracted ${ocrLines.size} lines")

        callBack(ocrLines)
    }

    companion object {
        private const val TAG = "HSKOCR"
    }
}