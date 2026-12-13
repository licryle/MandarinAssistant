package fr.berliat.hskwidget

import android.app.Application

import androidx.work.Configuration

/**
 * fix/05: on-demand WorkManager initialization.
 *
 * WorkManagerInitializer is removed from androidx.startup (see AndroidManifest.xml)
 * so WorkManager no longer initializes eagerly before the first Activity runs
 * (~10 ms of main-thread work on every process start). WorkManager 2.12 supports
 * on-demand initialization, but only when the Application implements
 * [Configuration.Provider]: the first [androidx.work.WorkManager.getInstance]
 * call then initializes WorkManager synchronously on the calling thread instead
 * of throwing IllegalStateException.
 *
 * The configuration matches what WorkManagerInitializer used to apply (defaults,
 * no manifest metadata), so the end state is identical — initialization just
 * happens later, on whichever thread first needs WorkManager (in practice the
 * widget IO coroutines launched from MainActivity.onCreate).
 */
class HskWidgetApplication : Application(), Configuration.Provider {
    override val workManagerConfiguration: Configuration
        get() = Configuration.Builder().build()
}