package fr.berliat.hskwidget.core

import android.util.Log
import com.huaban.analysis.jieba.JiebaSegmenter
import fr.berliat.hsktextviews.HSKTextSegmenter
import fr.berliat.hsktextviews.HSKTextSegmenterListener
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

class JiebaHSKTextSegmenter: HSKTextSegmenter {
    override var listener: HSKTextSegmenterListener? = null
    var segmenter: JiebaSegmenter? = null
        private set

    private val preloadMutex = Mutex()

    override suspend fun preload() {
        preloadMutex.withLock {
            // The startup deferral and an on-demand pull-forward (Reader opened
            // before the delay expires) can race: load the dictionary only once.
            if (segmenter != null) return@withLock

            var seg: JiebaSegmenter?

            withContext(Dispatchers.IO) {
                Log.d(TAG, "Loading JiebaSegmenter")
                seg = JiebaSegmenter()
                Log.d(TAG, "Finished Loading JiebaSegmenter")
            }

            withContext(Dispatchers.Main) {
                segmenter = seg
                listener?.onIsSegmenterReady()
            }
        }
    }

    override fun isReady(): Boolean {
        return segmenter != null
    }

    override fun segment(text: String): Array<String>? {
        if (! isReady())
            return null
        else {
            val words = mutableListOf<String>()
            segmenter!!.process(text, JiebaSegmenter.SegMode.SEARCH).forEach {
                words.add(it.word.toString())
            }

            return words.toTypedArray()
        }
    }

    companion object {
        private const val TAG = "HSKTextSegmenterJieba"
    }
}