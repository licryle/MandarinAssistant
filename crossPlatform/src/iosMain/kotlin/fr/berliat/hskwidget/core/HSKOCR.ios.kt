package fr.berliat.hskwidget.core

import co.touchlab.kermit.Logger
import io.github.vinceglb.filekit.PlatformFile
import io.github.vinceglb.filekit.path

import kotlinx.cinterop.useContents
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

import platform.UIKit.UIImage
import platform.Vision.VNImageRequestHandler
import platform.Vision.VNRecognizedText
import platform.Vision.VNRecognizedTextObservation
import platform.Vision.VNRecognizeTextRequest
import platform.Vision.VNRequestTextRecognitionLevelAccurate

actual class HSKOCR actual constructor() {
	actual fun init() {}

	@OptIn(kotlinx.cinterop.ExperimentalForeignApi::class)
	actual suspend fun process(
		imagePath: PlatformFile,
		successCallback: (List<OcrLine>?) -> Unit,
		failureCallBack: (Exception) -> Unit
	) = withContext(Dispatchers.Main) {
		try {
			Logger.d(tag = TAG, messageString = "recognizeText starting for path: ${imagePath.path}")
			val imagePathString = imagePath.path ?: run {
				failureCallBack(Exception("Image path is null"))
				return@withContext
			}

			val image = UIImage.imageWithContentsOfFile(imagePathString)
			if (image == null) {
				failureCallBack(Exception("Image load failed for path: $imagePathString"))
				return@withContext
			}

			val cgImage = image?.CGImage
			Logger.d(tag = TAG, messageString = "Image loaded, CGImage available")

			val handler = VNImageRequestHandler(cgImage, options = emptyMap<Any?, Any?>())

			val request = VNRecognizeTextRequest { request, error ->
				if (error != null) {
					failureCallBack(Exception(error.localizedDescription))
					return@VNRecognizeTextRequest
				}

				val observations =
					request?.results as? List<VNRecognizedTextObservation> ?: emptyList()

				Logger.d(tag = TAG, messageString = "Found ${observations.size} text observations in image.")

				// Vision boxes are normalized with a bottom-left origin; convert them to the
				// top-left origin space used by OcrBox (scaled by 1000).
				val ocrElements = observations.mapNotNull { observation ->
					val candidates: List<VNRecognizedText> = observation.topCandidates(1u) as List<VNRecognizedText>
					val topCandidate: VNRecognizedText? = candidates.firstOrNull()

					val textResult: String = topCandidate?.string ?: ""
					Logger.d(tag = TAG, messageString = "Candidate string found: $textResult")

					if (textResult.isEmpty()) return@mapNotNull null

					// boundingBox is returned as a CValue<CGRect>; useContents unwraps the C struct
					// and gives us the CGRect receiver to read origin/size fields.
					observation.boundingBox.useContents {
						OcrElement(
							text = textResult,
							box = OcrBox(
								left = (origin.x * 1000).toFloat(),
								top = ((1.0 - (origin.y + size.height)) * 1000).toFloat(),
								right = ((origin.x + size.width) * 1000).toFloat(),
								bottom = ((1.0 - origin.y) * 1000).toFloat()
							)
						)
					}
				}

				val ocrLines = OcrPinyinStripper.groupIntoLines(ocrElements)

				Logger.i(tag = TAG, messageString = "OCR extraction complete, ${ocrLines.size} lines")
				successCallback(ocrLines)
			}.apply {
				recognitionLevel = VNRequestTextRecognitionLevelAccurate
				recognitionLanguages = listOf("zh-Hans", "zh-Hant")
			}

			Logger.d(tag = TAG, messageString = "Performing Vision requests")
			handler.performRequests(listOf(request), error = null)
		} catch (e: Exception) {
			failureCallBack(e)
		}
	}

	companion object {
		private const val TAG = "HSKOCR"
	}
}
