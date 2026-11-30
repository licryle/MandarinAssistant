package fr.berliat.hskwidget.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.backhandler.BackHandler
import androidx.compose.ui.platform.LocalFocusManager
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.toRoute
import kotlinx.coroutines.withContext

import fr.berliat.hskwidget.domain.SearchQuery
import fr.berliat.hskwidget.core.IntentSources
import fr.berliat.hskwidget.ui.application.AppViewModel
import fr.berliat.hskwidget.ui.screens.OCR.CaptureImageScreen
import fr.berliat.hskwidget.ui.screens.reader.ReaderScreen
import fr.berliat.hskwidget.ui.screens.about.AboutScreen
import fr.berliat.hskwidget.ui.screens.annotate.AnnotateScreen
import fr.berliat.hskwidget.ui.screens.config.ConfigScreen
import fr.berliat.hskwidget.ui.screens.dictionary.DictionarySearchScreen
import fr.berliat.hskwidget.ui.screens.support.SupportScreen
import fr.berliat.hskwidget.ui.screens.widget.WidgetsListScreen
import fr.berliat.hskwidget.ui.screens.wordlist.WordListScreen
import fr.berliat.hskwidget.ui.components.LoadingView
import fr.berliat.hskwidget.core.AppDispatchers
import fr.berliat.hskwidget.core.HSKAppServices
import fr.berliat.hskwidget.ui.screens.config.ConfigViewModel
import fr.berliat.hskwidget.ui.widget.FlashcardWidgetProvider

import io.github.vinceglb.filekit.PlatformFile
import io.github.vinceglb.filekit.exists
import io.github.vinceglb.filekit.absolutePath

import kotlin.reflect.typeOf

@Suppress("DEPRECATION")
@OptIn(ExperimentalComposeUiApi::class)
@Composable
fun AppNavHost(viewModel : AppViewModel, navController: NavHostController) {
    val focusManager = LocalFocusManager.current

    LaunchedEffect(navController) {
        viewModel.navigationManager.navigationEvents.collect { event ->
            when (event) {
                is NavigationEvent.Push -> {
                    // Only clear focus if we are navigating to a screen other than the Dictionary.
                    // This prevents the keyboard from dismissing during live search updates or
                    // when navigating to results while typing.
                    if (event.screen !is Screen.Dictionary) {
                        focusManager.clearFocus()
                    }
                    navController.navigate(event.screen)
                }

                is NavigationEvent.RestoreSearch -> {
                    viewModel.appConfig.searchQuery.value = SearchQuery.processSearchQuery(event.query)
                }

                is NavigationEvent.Back -> {
                    val target = event.previous
                    val popped = target?.let { previous ->
                        navController.popBackStack(previous, inclusive = false)
                    } ?: false
                    if (!popped && navController.previousBackStackEntry != null) {
                        // Either the mirror had no logical previous, or it and
                        // the host drifted apart (e.g. the target is already on
                        // top). Unwind exactly one entry, but never the last
                        // one: popping the root would leave an empty NavHost.
                        navController.popBackStack()
                    }
                }
            }
        }
    }

    NavHost(navController = navController, startDestination = Screen.Dictionary()) {
        composable<Screen.Dictionary>(
            typeMap = mapOf(typeOf<IntentSources>() to IntentSourcesNavType)
        ) { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Dictionary>()

            LaunchedEffect(Unit) {
                // One-shot sync of an explicit route query into the persisted
                // search pref. No prefs-derived start destination anymore, so
                // this is the only writer on entry.
                args.search?.let { raw ->
                    viewModel.appConfig.searchQuery.value = SearchQuery.processSearchQuery(raw)
                }
            }

            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            DictionarySearchScreen(
                initialIntentSource = args.source,
                onAnnotate = { word ->
                    viewModel.navigationManager.navigate(Screen.Annotate(word.simplified))
                },
                onSearchTerm = { term ->
                    viewModel.navigationManager.navigateSearch(
                        Screen.Dictionary(
                            SearchQuery.fromString(term).copy(exactWord = true).toString()),
                        viewModel.appConfig.searchQuery.value.toString()
                    )
                },
                onNavigate = { screen ->
                    if (screen is Screen.Reader) {
                        viewModel.navigationManager.navigateTransient(screen)
                    } else {
                        viewModel.navigationManager.navigate(screen)
                    }
                }
            )
        }

        composable<Screen.Annotate> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Annotate>()

            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            AnnotateScreen(
                word = args.simplifiedWord,
                onSaveSuccess = { viewModel.navigationManager.back() },
                onDeleteSuccess = { viewModel.navigationManager.back() },
            )
        }

        composable<Screen.Lists> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Lists>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            WordListScreen(
                onClickList = { list ->
                    val sq = SearchQuery(inListName = list.name)
                    viewModel.navigationManager.navigate(Screen.Dictionary(sq.toString()))
                }
            )
        }

        composable<Screen.Support> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Support>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            SupportScreen()
        }

        composable<Screen.About> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.About>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            AboutScreen()
        }

        composable<Screen.Widgets> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Widgets>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            WidgetsListScreen(
                selectedWidgetId = args.widgetId,
                onWidgetPreferenceSaved = {
                    if (args.expectsActivityResult && args.widgetId != null) {
                        viewModel.finalizeWidgetConfiguration(args.widgetId)
                    }
                },
                expectsActivityResult = args.expectsActivityResult
            )
        }

        composable<Screen.Config> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Config>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            ConfigScreen(
                viewModel = ConfigViewModel(
                    appConfig = HSKAppServices.appPreferences,
                    widgetProvider = FlashcardWidgetProvider(),
                    ankiDelegate = HSKAppServices.ankiDelegate,
                    gDriveBackup = HSKAppServices.gDriveBackup,
                    onRestoreSuccess = { viewModel.navigationManager.navigate(Screen.Dictionary("")) }
                ),
            )
        }

        composable<Screen.OCRCapture> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.OCRCapture>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            CaptureImageScreen(onImageReady = { imageFile: PlatformFile ->
                viewModel.navigationManager.navigate(Screen.Reader(
                    preText = args.preText,
                    imageFilePath = imageFile.absolutePath(),
                    allowPicture = true,
                    couldAnnotate = false
                ))
            })
        }

        composable<Screen.Reader> { backStackEntry ->
            val args = backStackEntry.toRoute<Screen.Reader>()
            LaunchedEffect(args) {
                viewModel.navigationManager.noteScreen(args)
            }

            // File existence is disk I/O: never run it during composition (StrictMode
            // DiskReadViolation / main-thread jank). Resolve it on an IO dispatcher and
            // gate the screen until the check completes so we neither crash nor show a
            // spurious "no text" warning or start OCR on a missing file.
            val imageFilePath = args.imageFilePath
            var imageFile by remember(imageFilePath) { mutableStateOf<PlatformFile?>(null) }
            var isFileCheckDone by remember(imageFilePath) { mutableStateOf(imageFilePath == null) }

            LaunchedEffect(imageFilePath) {
                if (imageFilePath == null) {
                    imageFile = null
                    isFileCheckDone = true
                } else {
                    imageFile = withContext(AppDispatchers.IO) {
                        val f = PlatformFile(imageFilePath)
                        if (f.exists()) f else null
                    }
                    isFileCheckDone = true
                }
            }

            if (!isFileCheckDone) {
                LoadingView()
            } else {
                ReaderScreen(
                    preText = args.preText,
                    imageFile = imageFile,
                    allowPicture = args.allowPicture,
                    couldAnnotate = args.couldAnnotate,
                    onFavoriteClick = { word -> viewModel.navigationManager.navigate(Screen.Annotate(word.simplified)) },
                    onClickOCRAdd = { preText -> viewModel.navigationManager.navigate(Screen.OCRCapture(preText)) },
                    onSearchTerm = { query ->
                        viewModel.navigationManager.navigateSearch(
                            Screen.Dictionary(SearchQuery.fromString(query).copy(exactWord = true).toString()),
                            viewModel.appConfig.searchQuery.value.toString()
                        )
                    }
                )
            }
        }
    }

    // System back unwinds through NavigationManager so the mirrored stack and
    // the host stack stay in step. Composed after NavHost so it takes
    // precedence over the NavHost's own back handler.
    //
    // `visibleEntries` is only read to recompose when the stack changes:
    // `previousBackStackEntry` ignores navigation-graph entries, so this stays
    // disabled at the root and lets the system exit the app.
    val visibleEntries by navController.visibleEntries.collectAsState()
    val canGoBack = visibleEntries.isNotEmpty() &&
        navController.previousBackStackEntry != null
    BackHandler(enabled = canGoBack) {
        viewModel.navigationManager.back()
    }
}
