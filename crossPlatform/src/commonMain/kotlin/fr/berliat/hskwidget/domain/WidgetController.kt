package fr.berliat.hskwidget.domain

import co.touchlab.kermit.Logger

import fr.berliat.hskwidget.core.AppDispatchers
import fr.berliat.hskwidget.core.ExpectedLogging
import fr.berliat.hskwidget.core.Logging
import fr.berliat.hskwidget.core.Utils
import fr.berliat.hskwidget.core.HSKAppServices
import fr.berliat.hskwidget.data.model.AnnotatedChineseWord
import fr.berliat.hskwidget.data.model.WordListWithCount
import fr.berliat.hskwidget.data.store.ChineseWordsDatabase
import fr.berliat.hskwidget.data.store.WidgetPreferencesStore

import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext

expect class WidgetController : CommonWidgetController

expect suspend fun getWidgetControllerInstance(
    widgetStore: WidgetPreferencesStore,
    database: ChineseWordsDatabase
): WidgetController

open class CommonWidgetController(
    val widgetStore: WidgetPreferencesStore,
    val database: ChineseWordsDatabase
    ) {
    companion object {
        private const val TAG = "CommonWidgetController"
    }

    protected val widgetId = widgetStore.widgetId
    protected val simplified: StateFlow<String> = widgetStore.currentWord.asStateFlow()

    val widgetListDAO = HSKAppServices.database.widgetListDAO()
    val wordListDAO = HSKAppServices.database.wordListDAO()
    val annotatedWordDAO = HSKAppServices.database.annotatedChineseWordDAO()

    var currentWord : AnnotatedChineseWord? = null


    fun speakWord() {
        Utils.playWordInBackground(simplified.value)
    }

    suspend fun redraw() {
        val cachedWord = currentWord
        if (cachedWord != null) {
            redrawWidget(cachedWord)
            return
        }

        // A widget controller can be created in a fresh process, where currentWord
        // is not populated yet. The simplified form is persisted, so restore the
        // full word from the database before deciding the widget is unconfigured.
        val storedSimplified = simplified.value
        if (storedSimplified.isNotEmpty()) {
            val restored = try {
                annotatedWordDAO.getFromSimplified(storedSimplified)
            } catch (e: Exception) {
                Logger.e(tag = TAG, messageString = "redraw: could not restore cached word for widget $widgetId", throwable = e)
                null
            }
            if (restored != null) {
                Logger.i(tag = TAG, messageString = "redraw: restored cached word for widget $widgetId: $restored")
                currentWord = restored
                redrawWidget(restored)
                return
            }
        }

        // Only an unconfigured widget (no lists at all) should show the empty layout.
        val isConfigured = try {
            getAllowedLists().isNotEmpty()
        } catch (e: Exception) {
            Logger.e(tag = TAG, messageString = "redraw: could not check lists for widget $widgetId", throwable = e)
            false
        }
        if (!isConfigured) {
            Logger.w(tag = TAG, messageString = "redraw: no word and no configured lists for widget $widgetId")
            redrawWidget(null)
            return
        }

        // The widget is configured but its word can't be resolved (e.g. deleted
        // from the DB, or a restored list with no entries). Refresh instead of
        // replacing a valid widget with the "not configured" layout.
        Logger.w(tag = TAG, messageString = "redraw: configured widget $widgetId has no usable word, refreshing")
        updateWord()
    }

    suspend fun updateWord() = withContext(AppDispatchers.IO) {
        try {
            val allowedListIds = getAllowedLists().map { it.wordList.id }
            if (allowedListIds.isEmpty()) {
                Logger.w(tag = TAG, messageString = "updateWord: no allowed lists for widget $widgetId, keeping cached word")
                return@withContext
            }
            val newWord =
                annotatedWordDAO.getRandomWordFromLists(
                    allowedListIds,
                    arrayOf(simplified.value)
                )

            if (newWord == null) {
                // Lists exist but no eligible word was found (empty list, or only the
                // current word). Keep the cached word instead of wiping it and
                // drawing the "not configured" layout.
                Logger.w(tag = TAG, messageString = "updateWord: no word available for widget $widgetId, keeping cached word")
                return@withContext
            }

            Logger.i(tag = TAG, messageString = "getNewWord: Got a new word, maybe: $newWord")

            // Persist it in preferences for cross-App convenience
            widgetStore.currentWord.value = newWord.simplified
            currentWord = newWord
            redrawWidget(newWord)
        } catch (e: Exception) {
            // Transient storage failures (e.g. SQLITE_IOERR_SHORT_READ 522 during
            // a DB file swap or on dying flash) must skip one reload, not crash.
            Logger.e(tag = TAG, messageString = "updateWord failed for widget $widgetId, keeping cached word", throwable = e)
            try { Logging.logCrashalytics(e) } catch (_: Exception) {}
            try {
                Logging.logAnalyticsError(TAG, "WidgetUpdateWordFailure", (e.message?.take(120) ?: e::class.simpleName.orEmpty()))
            } catch (_: Exception) {}
        }
    }

    protected open suspend fun redrawWidget(word: AnnotatedChineseWord?) {}

    fun openDictionary() {
        val query = SearchQuery.fromString(simplified.value).copy(
            ignoreAnnotation = true
        )

        Logging.logAnalyticsEvent(
            Logging.ANALYTICS_EVENTS.WIDGET_OPEN_DICTIONARY,
            mapOf(
                "SOURCE" to "widget",
                "WIDGET_ID" to widgetId.toString(),
                "QUERY_LEN" to simplified.value.length.toString()
            )
        )
        Utils.openAppForSearchQuery(query)
    }

    suspend fun getAllowedLists(): List<WordListWithCount> = withContext(AppDispatchers.IO) {
        val widgetListIds = widgetListDAO.getListsForWidget(widgetId)
        val lists = wordListDAO.getAllLists()

        return@withContext lists.filter { widgetListIds.contains(it.wordList.id) }
    }
}