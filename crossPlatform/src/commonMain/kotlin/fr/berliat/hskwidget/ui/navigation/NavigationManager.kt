package fr.berliat.hskwidget.ui.navigation

import fr.berliat.hskwidget.core.Logging.logAnalyticsScreenView

import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.update

/** What the host should do with its own navigation stack. */
sealed interface NavigationEvent {
    /** Push [screen] on top of the host back stack. */
    data class Push(val screen: Screen) : NavigationEvent

    /**
     * Put back the search query that was displayed before a dictionary search
     * was left. Sent before [Back] so the destination recomposes with it.
     */
    data class RestoreSearch(val query: String) : NavigationEvent

    /**
     * Go back to [previous]. A null [previous] means the mirrored stack is at
     * its root while the host can still pop, so the host should just pop once.
     */
    data class Back(val previous: Screen?) : NavigationEvent
}

/**
 * Per-[fr.berliat.hskwidget.ui.application.AppViewModel] navigation state.
 *
 * Deliberately not a singleton: when Android starts a second activity for a
 * widget configuration, that activity gets its own manager (and therefore its
 * own event channel), so one host can no longer consume the other host's
 * navigation commands. Callers that need to reach the host go through the
 * `AppViewModel` they already own.
 *
 * The mirror is written here, synchronously with the navigation commands —
 * destinations only report which screen is visible. Letting destinations add
 * entries themselves made back handling depend on effect ordering (a Reader
 * opened from Dictionary sometimes ended up on the mirror and back popped to
 * it instead of to the search).
 */
class NavigationManager {
    /**
     * One-shot navigation commands. A channel (rather than a replaying shared
     * flow) so a command that was already handled is not replayed to a new
     * collector after the host is recreated, which used to push duplicates.
     */
    private val _navigationEvents = Channel<NavigationEvent>(Channel.BUFFERED)
    val navigationEvents: Flow<NavigationEvent> = _navigationEvents.receiveAsFlow()

    /** The app's start destination, always kept at the bottom of the mirror. */
    private val ROOT_SCREEN = Screen.Dictionary()
    private val _stackScreen = MutableStateFlow(
        ArrayDeque<Screen>().apply {
            add(ROOT_SCREEN)
        }
    )
    val stackScreen = _stackScreen.asStateFlow()

    private val _currentScreen = MutableStateFlow<Screen>(ROOT_SCREEN)
    val currentScreen: StateFlow<Screen> = _currentScreen.asStateFlow() // Expose as StateFlow

    private val _ocrScreens = MutableStateFlow(ArrayDeque<Screen>())
    val ocrScreens = _ocrScreens.asStateFlow()

    /** Query displayed before each dictionary entry replaced it. */
    private val searchOrigins = mutableMapOf<Screen, String>()

    /** True while a Reader opened as a failed-search fallback is visible. */
    private var transientReaderVisible = false

    /**
     * Report the screen that is actually on screen (for UI and analytics).
     * This deliberately does not touch the mirrored stack.
     */
    fun noteScreen(screen: Screen) {
        _currentScreen.update { screen }
        if (screen is Screen.Reader) _ocrScreens.value.add(screen)
        logCurrentScreen()
    }

    fun navigate(screen: Screen) {
        transientReaderVisible = false
        pushToMirror(screen)
        // Commands are emitted synchronously and in call order: dispatching
        // them on an IO scope could reorder a push and a back.
        _navigationEvents.trySend(NavigationEvent.Push(screen))
    }

    /**
     * Push a Dictionary reached from a search term (antonym, example, word in
     * the Reader...). Remember the query that was on screen before it so that
     * leaving it can put that search back.
     */
    fun navigateSearch(screen: Screen, originQuery: String) {
        searchOrigins[screen] = originQuery
        navigate(screen)
    }

    /**
     * Push a Reader opened as the fallback for a query missing from the
     * dictionary. It is transparent to back navigation: unwinding it must also
     * unwind the failed dictionary search that produced it.
     */
    fun navigateTransient(screen: Screen) {
        transientReaderVisible = true
        _navigationEvents.trySend(NavigationEvent.Push(screen))
    }

    /**
     * Returns to an entry that is already in the stack instead of pushing a
     * duplicate of it (used by the "continue reading" reminder). Falls back to
     * a normal push when the screen is no longer in the mirror.
     */
    fun backTo(screen: Screen) {
        val index = _stackScreen.value.indexOfLast { it == screen }
        if (index < 0) {
            navigate(screen)
            return
        }
        if (index == _stackScreen.value.lastIndex && !transientReaderVisible) {
            return
        }

        // The entry just above the target held the query that was on screen
        // before it was pushed. Restoring it matters when the target is the
        // start destination, whose route carries no query of its own.
        restoreOriginOf(_stackScreen.value.getOrNull(index + 1))
        while (_stackScreen.value.size > index + 1) {
            searchOrigins.remove(_stackScreen.value.removeLast())
        }
        transientReaderVisible = false
        _currentScreen.update { screen }
        logCurrentScreen()
        _navigationEvents.trySend(NavigationEvent.Back(screen))
    }

    /**
     * Pops the current screen and asks the host to go back to the previous one.
     * Keeping this here means every back gesture (system, toolbar, save
     * callbacks) unwinds through the same stack.
     */
    fun back() {
        val popped = if (_stackScreen.value.size > 1) {
            _stackScreen.value.removeLast()
        } else {
            null
        }
        restoreOriginOf(popped)
        popped?.let { searchOrigins.remove(it) }
        transientReaderVisible = false
        val previous = _stackScreen.value.lastOrNull()

        // Even without a logical previous (mirror at its root) the host may
        // still pop a duplicate entry, so keep the reported screen on the
        // mirror's top instead of leaving it on the popped screen.
        val current = previous ?: _stackScreen.value.firstOrNull()
        current?.let {
            _currentScreen.update { it }
            logCurrentScreen()
        }

        _navigationEvents.trySend(NavigationEvent.Back(previous))
    }

    private fun restoreOriginOf(screen: Screen?) {
        screen?.let { searchOrigins[it] }?.let {
            _navigationEvents.trySend(NavigationEvent.RestoreSearch(it))
        }
    }

    private fun pushToMirror(screen: Screen) {
        // Keep this a strict 1:1 mirror of the host entries: identical routes
        // (the same query searched twice) are distinct entries in the host too,
        // and trimming older ones would make back() jump to the wrong screen.
        _stackScreen.value.add(screen)
    }

    private fun logCurrentScreen() {
        logAnalyticsScreenView(_currentScreen.value::class.simpleName ?: "UNKNOWN_SCREEN")
    }
}
