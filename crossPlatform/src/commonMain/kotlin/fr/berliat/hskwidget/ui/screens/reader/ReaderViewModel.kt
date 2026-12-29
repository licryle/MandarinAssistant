package fr.berliat.hskwidget.ui.screens.reader

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.CreationExtras

import co.touchlab.kermit.Logger

import fr.berliat.hsktextviews.HSKTextSegmenter
import fr.berliat.hskwidget.core.Utils
import fr.berliat.hskwidget.core.HSKOCR
import fr.berliat.hskwidget.core.OcrLine
import fr.berliat.hskwidget.core.OcrPinyinStripper
import fr.berliat.hskwidget.data.dao.AnnotatedChineseWordDAO
import fr.berliat.hskwidget.data.dao.ChineseWordFrequencyDAO
import fr.berliat.hskwidget.data.model.AnnotatedChineseWord
import fr.berliat.hskwidget.data.repo.ChineseWordFrequencyRepo
import fr.berliat.hskwidget.data.store.AppPreferencesStore

import fr.berliat.hskwidget.Res
import fr.berliat.hskwidget.core.AppDispatchers
import fr.berliat.hskwidget.core.HSKAppServices
import fr.berliat.hskwidget.core.Locale
import fr.berliat.hskwidget.core.Logging
import fr.berliat.hskwidget.core.SnackbarType
import fr.berliat.hskwidget.ocr_display_no_text_found
import fr.berliat.hskwidget.ocr_display_ocr_failed
import fr.berliat.hskwidget.ocr_display_word_not_found

import io.github.vinceglb.filekit.PlatformFile
import io.github.vinceglb.filekit.exists
import io.github.vinceglb.filekit.path
import kotlinx.coroutines.CoroutineScope

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable

import org.jetbrains.compose.resources.StringResource
import kotlin.reflect.KClass

import kotlin.time.Duration.Companion.milliseconds

class ReaderViewModel(
    savedStateHandle: SavedStateHandle,
    private val appPreferences: AppPreferencesStore,
    private val annotatedChineseWordDAO: AnnotatedChineseWordDAO,
    chineseWordFrequencyDAO: ChineseWordFrequencyDAO,
    private val segmenter : HSKTextSegmenter) : ViewModel() {

    @Serializable
    data class UiState(
        val text: String = "",
        val clickedWords: Map<String, String> = emptyMap(),
        val selectedWord: AnnotatedChineseWord? = null,

        // UI Status (Indicators)
        val isProcessing: Boolean = false,
        val isSegmenterReady: Boolean = false
    )

    private val _uiState: MutableStateFlow<UiState> = MutableStateFlow(UiState())
    val uiState: StateFlow<UiState> = _uiState.asStateFlow()

    val dictionaryLocale: StateFlow<Locale> = appPreferences.dictionaryLocale.asStateFlow()
        .map { Locale.resolve(it) }
        .stateIn(CoroutineScope(AppDispatchers.Main), SharingStarted.Eagerly, Locale.resolve(appPreferences.dictionaryLocale.value))


    val showPinyins: StateFlow<Boolean> = appPreferences.readerShowAllPinyins.asStateFlow()
        .map { it }
        .stateIn(CoroutineScope(AppDispatchers.Main), SharingStarted.Eagerly, appPreferences.readerShowAllPinyins.value)


    val separateWords: StateFlow<Boolean> = appPreferences.readerSeparateWords.asStateFlow()
        .map { it }
        .stateIn(CoroutineScope(AppDispatchers.Main), SharingStarted.Eagerly, appPreferences.readerSeparateWords.value)


    val readerTextSize: StateFlow<Float> = appPreferences.readerTextSize.asStateFlow()
        .map { it.value }
        .stateIn(CoroutineScope(AppDispatchers.Main), SharingStarted.Eagerly, appPreferences.readerTextSize.value.value)

    val dictTextSize: StateFlow<Float> = appPreferences.dictionaryTextSize.asStateFlow()
        .map { it.value }
        .stateIn(CoroutineScope(AppDispatchers.Main), SharingStarted.Eagerly, appPreferences.dictionaryTextSize.value.value)


    private val frequencyWordsRepo: ChineseWordFrequencyRepo = ChineseWordFrequencyRepo(
        chineseWordFrequencyDAO,
        annotatedChineseWordDAO
    )

    // Base text (e.g. a picture caption) and the structured results of every OCR
    // run, kept so printed-pinyin stripping can be re-applied when the reader
    // toggle changes, without re-running OCR.
    private var baseText: String = ""
    private val ocrResults: MutableList<List<OcrLine>> = mutableListOf()

    fun setText(s: String) {
        baseText = s
        rebuildText()
    }

    /**
     * Rebuilds the displayed text from the base text and every OCR run, applying the
     * current "remove printed pinyin" preference so toggling it updates text that was
     * already OCR'd.
     */
    private fun rebuildText(removePinyin: Boolean = appPreferences.readerRemovePinyin.value) {
        val sb = StringBuilder()
        if (baseText.isNotEmpty()) sb.append(baseText)
        for (lines in ocrResults) {
            val flattened = OcrPinyinStripper.process(lines, removePinyin)
            if (flattened.isNotEmpty()) {
                if (sb.isNotEmpty()) sb.append("\n\n")
                sb.append(flattened)
            }
        }
        _uiState.update { it.copy(text = sb.toString()) }
    }

    private val _error = MutableStateFlow<StringResource?>(null)
    val error: StateFlow<StringResource?> = _error
    fun setError(e: StringResource) { _error.value = e }

    val wordSeparator = WORD_SEPARATOR

    init {
        // Re-apply the "remove printed pinyin" preference to already-OCR'd text
        // whenever the reader toggle changes, without re-running OCR.
        viewModelScope.launch(AppDispatchers.IO) {
            appPreferences.readerRemovePinyin.asStateFlow().collect { removePinyin ->
                rebuildText(removePinyin)
            }
        }

        viewModelScope.launch(AppDispatchers.IO) {
            // The segmenter preload is deferred at startup to protect TTFS, but
            // the Reader blocks on isReady() from the moment it opens (e.g. a
            // dictionary-miss query is handed off here). Pull the dictionary
            // load forward instead of idling until the deferral expires.
            HSKAppServices.preloadSegmenterNow()

            while (!segmenter.isReady()) {
                println("Still waiting for segmenter to come online")

                // Wait before checking again (important — don’t busy loop!)
                delay(100.milliseconds)
            }

            _uiState.update { it.copy(isSegmenterReady = true) }
        }
    }

    fun augmentWordFrequencyAppeared(words: List<Pair<String, String>>) {
        viewModelScope.launch(AppDispatchers.IO) {
            frequencyWordsRepo.incrementAppeared(words.groupingBy { it.first }.eachCount())
        }
    }

    fun augmentWordFrequencyConsulted(hanzi: String) {
        viewModelScope.launch(AppDispatchers.IO) {
            frequencyWordsRepo.incrementConsulted(hanzi)
        }
    }

    suspend fun fetchWord(hanzi: String): AnnotatedChineseWord? = withContext(AppDispatchers.IO) {
        Logger.d(tag = TAG, messageString = "Searching for $hanzi")

        try {
            val word = annotatedChineseWordDAO.getFromSimplified(hanzi)
            Logger.d(tag = TAG, messageString = "Search returned for $hanzi")

            return@withContext word
        } catch (e: Exception) {
            // Code for handling the exception
            Logger.e(tag = TAG, messageString = "$e")
            return@withContext null
        }
    }

    fun fetchWordForDisplay(simplified: String) {
        viewModelScope.launch(AppDispatchers.IO) {
            // Switch to the IO dispatcher to perform background work
            val annotatedWord = fetchWord(simplified)

            if (annotatedWord == null) {
                HSKAppServices.snackbar.show(SnackbarType.WARNING, Res.string.ocr_display_word_not_found)

                withContext(Dispatchers.Main) {
                    Utils.copyToClipBoard(simplified)
                }

                Logging.logAnalyticsEvent(Logging.ANALYTICS_EVENTS.OCR_WORD_NOTFOUND)
            } else {
                _uiState.update { it.copy(selectedWord = annotatedWord) }
                val pinyin = ((annotatedWord.word?.pinyins ?: annotatedWord.annotation?.pinyins) ?: "").toString()

                _uiState.update { it.copy(clickedWords = it.clickedWords + (annotatedWord.simplified to pinyin)) }

                augmentWordFrequencyConsulted(annotatedWord.simplified)
                Logging.logAnalyticsEvent(Logging.ANALYTICS_EVENTS.OCR_WORD_FOUND)
            }
        }
    }

    fun copyToClipboard(word: AnnotatedChineseWord) {
        Utils.copyToClipBoard(word.simplified)
    }

    fun speakWord(word: AnnotatedChineseWord) {
        Utils.playWordInBackground(word.simplified)
    }

    fun recognizeText(imagePath: PlatformFile) {
        Logger.d(tag = TAG, messageString = "recognizeText starting for ${imagePath.path}")
        viewModelScope.launch(AppDispatchers.IO) {
            _uiState.update { it.copy(isProcessing = true) }
            if (!imagePath.exists()) {
                Logger.w(tag = TAG, messageString = "Image file missing: ${imagePath.path}")
                _error.value = Res.string.ocr_display_ocr_failed
                _uiState.update { it.copy(isProcessing = false) }
                Logging.logAnalyticsEvent(
                    Logging.ANALYTICS_EVENTS.OCR_RECOGNIZE_FAIL,
                    mapOf("REASON" to "missing_file")
                )
                return@launch
            }
            HSKOCR().process(imagePath, { lines ->
                Logger.d(tag = TAG, messageString = "Recognized ${lines?.size ?: 0} lines")

                if (lines.isNullOrEmpty()) {
                    Logger.w(tag = TAG, messageString = "No text found in image")
                    _error.value = Res.string.ocr_display_no_text_found
                    Logging.logAnalyticsEvent(
                        Logging.ANALYTICS_EVENTS.OCR_RECOGNIZE_FAIL,
                        mapOf("REASON" to "no_text")
                    )
                } else {
                    Logger.i(tag = TAG, messageString = "Text recognition success. Adding ${lines.size} lines.")
                    ocrResults.add(lines)
                    Logging.logAnalyticsEvent(
                        Logging.ANALYTICS_EVENTS.OCR_RECOGNIZE_SUCCESS,
                        mapOf("TEXT_LEN" to OcrPinyinStripper.process(lines, appPreferences.readerRemovePinyin.value).length.toString())
                    )
                    rebuildText()
                }
                _uiState.update { it.copy(isProcessing = false) }
            }, { e ->
                Logger.e(tag = TAG, messageString = "Text recognition failed: ${e.message}", throwable = e)
                _error.value = Res.string.ocr_display_ocr_failed
                _uiState.update { it.copy(isProcessing = false) }

                Logging.logAnalyticsEvent(
                    Logging.ANALYTICS_EVENTS.OCR_RECOGNIZE_FAIL,
                    mapOf("REASON" to "error")
                )
                Logging.logAnalyticsError(
                    "OCR_DISPLAY",
                    "TextRecognitionFailed",
                    e.message ?: ""
                )
            })
        }
    }

    companion object {
        private const val TAG = "ReaderViewModel"

        const val WORD_SEPARATOR = "·"

        val FACTORY = object : ViewModelProvider.Factory {
            override fun <T : ViewModel> create(modelClass: KClass<T>, extras: CreationExtras): T {
                return ReaderViewModel(
                    savedStateHandle = extras.createSavedStateHandle(),
                    appPreferences = HSKAppServices.appPreferences,
                    annotatedChineseWordDAO = HSKAppServices.database.annotatedChineseWordDAO(),
                    chineseWordFrequencyDAO = HSKAppServices.database.chineseWordFrequencyDAO(),
                    segmenter = HSKAppServices.HSKSegmenter
                ) as T
            }
        }
    }
}