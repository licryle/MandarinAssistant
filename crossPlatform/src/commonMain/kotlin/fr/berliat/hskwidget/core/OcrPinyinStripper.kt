package fr.berliat.hskwidget.core

/**
 * Platform-neutral bounding box for an OCR element. Coordinates use a top-left origin;
 * Android provides raw pixels, iOS provides normalized coordinates scaled by 1000.
 */
data class OcrBox(
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float,
) {
    val width: Float get() = right - left
    val height: Float get() = bottom - top
}

/** Classification of a single OCR token (contiguous run of same script class). */
enum class OcrTokenKind {
    /** CJK ideograph — never stripped. */
    HANZI,

    /** Confident pinyin syllable: exact inventory match or tone-marked near-syllable. */
    PINYIN_STRONG,

    /** Possible pinyin syllable (fuzzy match), only assigned when spatial evidence exists. */
    PINYIN_WEAK,

    /** Latin letters that do not match the pinyin inventory. */
    LATIN,

    /** Digits, punctuation, symbols, whitespace. */
    OTHER,
}

/**
 * A token extracted from OCR text. [kind] is mutable because fuzzy tokens are upgraded
 * to [OcrTokenKind.PINYIN_WEAK] in a second pass, once spatial evidence is known.
 */
data class OcrToken(val text: String, var kind: OcrTokenKind)

/** One OCR element (ML Kit element / Vision observation) with its box, if available. */
data class OcrElement(val text: String, val box: OcrBox?)

/** A line of OCR elements, in reading order. */
data class OcrLine(val elements: List<OcrElement>)

/**
 * Strips printed pinyin from OCR results of children's books (hanzi with pinyin annotations
 * above), then flattens the result into a single string.
 *
 * The classifier is deliberately conservative: text is kept whenever the evidence for
 * printed pinyin is insufficient, so English titles or Latin text interleaved with Chinese
 * survive. A line is only dropped entirely when it contains no hanzi at all.
 *
 * iOS Vision returns one observation per visual line and drops the spaces between syllables,
 * so printed pinyin arrives as one long Latin run ("měi hòu wáng chū shì" -> "meihouwangchushi").
 * Such runs are segmented back into inventory syllables before classification (see
 * [segmentPinyinRun]), and pinyin merged into a hanzi observation is stripped from the
 * element text while the hanzi is kept (see [elementTextAfterStripping]).
 */
object OcrPinyinStripper {

    /** Verdict for a line of OCR elements. */
    private enum class LineVerdict {
        /** Keep every element of the line. */
        KEEP,

        /** Drop the whole line (it has no hanzi and looks like a pinyin annotation). */
        STRIP,

        /** Keep hanzi elements, drop elements that are pure pinyin. */
        STRIP_PINYIN_ELEMENTS,
    }

    // -- Segmentation tuning ----------------------------------------------------

    /**
     * Longest candidate considered during segmentation. Inventory bases are at most 6
     * letters (readings are capped at 7 characters including the tone digit); 7 leaves a
     * small margin without costing anything.
     */
    private const val MAX_BASE_LEN = 7

    /**
     * Shortest Latin run considered for segmentation. Below this length, segmentation is
     * skipped entirely: short English words ("banana") would otherwise segment cleanly into
     * inventory syllables.
     */
    private const val SEGMENT_MIN_LENGTH = 8

    /** Runs of at least this length may afford a second skipped character. */
    private const val LONG_RUN_LENGTH = 16

    /**
     * Classifies [lines] and returns the flattened text.
     *
     * When [removePinyin] is false, no stripping happens, but CJK-aware joining is still
     * applied (no space between CJK characters, single space otherwise, newline between
     * lines) so that syllables are never glued together.
     */
    fun process(lines: List<OcrLine>, removePinyin: Boolean): String {
        if (lines.isEmpty()) return ""

        // Pass 1: repair decomposed tone marks (OCR often emits base + combining mark)
        // and tokenize each element.
        val parsedLines = lines.map { line ->
            val parsedElements = line.elements.map { element ->
                val repaired = repairDecomposed(element.text)
                ParsedElement(element.copy(text = repaired), tokenize(repaired))
            }
            ParsedLine(parsedElements)
        }

        // Pass 2: spatial evidence — is this line small and close to a hanzi line?
        val spatialEvidence = computeSpatialEvidence(parsedLines)

        // Pass 3: upgrade Latin tokens where the annotation hypothesis is supported.
        if (removePinyin) {
            parsedLines.forEachIndexed { index, line ->
                val spatial = spatialEvidence[index]
                // Vision often merges a printed pinyin annotation into the hanzi
                // observation on the same line, so the line carries hanzi while the
                // pinyin element itself does not, and computeSpatialEvidence skips
                // hanzi-bearing lines entirely. The hanzi present anywhere on the line
                // is evidence enough for the annotation hypothesis.
                val lineHasHanzi = line.tokens.any { it.kind == OcrTokenKind.HANZI }
                line.elements.forEach { parsed ->
                    parsed.tokens.forEach { token ->
                        if (token.kind != OcrTokenKind.LATIN) return@forEach
                        // (a) Fuzzy single tokens next to hanzi become WEAK.
                        if (spatial && token.text.length >= 2 && PinyinSyllables.isNearSyllable(token.text)) {
                            token.kind = OcrTokenKind.PINYIN_WEAK
                            return@forEach
                        }
                        // (b) A long run that segments into inventory syllables is confident
                        // pinyin even without spaces — iOS Vision merges a whole visual line
                        // into one observation and drops the spaces between syllables. The
                        // upgrade needs supporting evidence: spatial proximity, hanzi on the
                        // same line, or tone marks inside the run.
                        if (token.text.length >= SEGMENT_MIN_LENGTH &&
                            (spatial || lineHasHanzi || PinyinSyllables.hasToneMark(token.text)) &&
                            segmentPinyinRun(token.text)
                        ) {
                            token.kind = OcrTokenKind.PINYIN_STRONG
                        }
                    }
                }
            }
        }

        // Pass 4: verdicts and flattening.
        val keptLines = mutableListOf<String>()
        parsedLines.forEachIndexed { index, line ->
            val verdict = if (!removePinyin) LineVerdict.KEEP else verdictFor(line, spatialEvidence[index])
            val keptText = when (verdict) {
                LineVerdict.KEEP -> flattenElements(line.elements.map { it.element.text })
                LineVerdict.STRIP -> null
                LineVerdict.STRIP_PINYIN_ELEMENTS -> {
                    val kept = line.elements.mapNotNull { elementTextAfterStripping(it) }
                    if (kept.isEmpty()) null else flattenElements(kept)
                }
            }
            if (keptText != null) keptLines.add(keptText)
        }
        return keptLines.joinToString("\n")
    }

    /**
     * Groups box-aware elements into lines by vertical overlap, sorting each line left to
     * right. Used by platforms whose OCR result is a flat list of observations (iOS Vision).
     * Elements without a box each form their own line.
     */
    fun groupIntoLines(elements: List<OcrElement>): List<OcrLine> {
        if (elements.isEmpty()) return emptyList()
        if (elements.any { it.box == null }) return elements.map { OcrLine(listOf(it)) }

        val sorted = elements.sortedBy { it.box!!.top }
        val groups = mutableListOf<MutableList<OcrElement>>()
        var current = mutableListOf(sorted[0])
        var groupBottom = sorted[0].box!!.bottom
        for (i in 1 until sorted.size) {
            val element = sorted[i]
            val box = element.box!!
            if (box.top <= groupBottom) {
                current.add(element)
                if (box.bottom > groupBottom) groupBottom = box.bottom
            } else {
                groups.add(current)
                current = mutableListOf(element)
                groupBottom = box.bottom
            }
        }
        groups.add(current)
        return groups.map { group -> OcrLine(group.sortedBy { it.box!!.left }) }
    }

    // -- Classification ---------------------------------------------------------

    private class ParsedElement(val element: OcrElement, val tokens: List<OcrToken>)

    private class ParsedLine(val elements: List<ParsedElement>) {
        val tokens: List<OcrToken> get() = elements.flatMap { it.tokens }
    }

    private fun verdictFor(line: ParsedLine, spatial: Boolean): LineVerdict {
        val tokens = line.tokens
        val hasHanzi = tokens.any { it.kind == OcrTokenKind.HANZI }
        if (hasHanzi) return LineVerdict.STRIP_PINYIN_ELEMENTS

        val letterTokens = tokens.filter {
            it.kind == OcrTokenKind.PINYIN_STRONG ||
                it.kind == OcrTokenKind.PINYIN_WEAK ||
                it.kind == OcrTokenKind.LATIN
        }
        if (letterTokens.isEmpty()) return LineVerdict.KEEP

        val pinyinCount = letterTokens.count {
            it.kind == OcrTokenKind.PINYIN_STRONG || it.kind == OcrTokenKind.PINYIN_WEAK
        }
        if (pinyinCount * 2 < letterTokens.size) return LineVerdict.KEEP

        val strongCount = letterTokens.count { it.kind == OcrTokenKind.PINYIN_STRONG }
        val toneMarked = letterTokens.any {
            it.kind == OcrTokenKind.PINYIN_STRONG && PinyinSyllables.hasToneMark(it.text)
        }
        // At least one confident syllable is required: a line made only of fuzzy matches
        // (English words like "the", "dog" that happen to be near-syllables) is never
        // stripped, no matter how strong the spatial evidence is.
        if (strongCount == 0) return LineVerdict.KEEP
        return if (spatial || toneMarked || strongCount >= 2) LineVerdict.STRIP else LineVerdict.KEEP
    }

    /**
     * Rebuilds the text of an element of a mixed (hanzi + pinyin) line, or null when the
     * element should be dropped entirely.
     *
     * Tokens partition the element text exactly, so the rebuild skips the text of every
     * confident pinyin token ([OcrTokenKind.PINYIN_STRONG]) and keeps everything else:
     *  - an element with hanzi keeps its hanzi and its non-pinyin text (the case where
     *    Vision merged printed pinyin into the hanzi observation);
     *  - a no-hanzi element whose letter tokens are a pinyin majority with at least one
     *    confident syllable is dropped (punctuation included);
     *  - a no-hanzi element with mixed or no evidence is kept unchanged.
     */
    private fun elementTextAfterStripping(parsed: ParsedElement): String? {
        val tokens = parsed.tokens
        if (tokens.isEmpty()) return parsed.element.text
        val hasHanzi = tokens.any { it.kind == OcrTokenKind.HANZI }
        if (!hasHanzi) {
            val letterTokens = tokens.filter {
                it.kind == OcrTokenKind.PINYIN_STRONG ||
                    it.kind == OcrTokenKind.PINYIN_WEAK ||
                    it.kind == OcrTokenKind.LATIN
            }
            if (letterTokens.isEmpty()) return parsed.element.text
            // Majority-pinyin element: drop it. Mirrors verdictFor — a single confident
            // syllable next to unrecognized Latin text (OCR error runs like
            // "meihouwangchd shi") is enough, but a run of fuzzy matches alone (English
            // words that happen to be near-syllables) is never dropped.
            val pinyinCount = letterTokens.count {
                it.kind == OcrTokenKind.PINYIN_STRONG || it.kind == OcrTokenKind.PINYIN_WEAK
            }
            val strongCount = letterTokens.count { it.kind == OcrTokenKind.PINYIN_STRONG }
            return if (pinyinCount * 2 >= letterTokens.size && strongCount >= 1) {
                null
            } else {
                parsed.element.text
            }
        }
        // Element with hanzi: remove the confident pinyin runs, keep everything else.
        val sb = StringBuilder()
        tokens.filter { it.kind != OcrTokenKind.PINYIN_STRONG }.forEach { sb.append(it.text) }
        return sb.toString().ifEmpty { null }
    }

    /** Splits text into runs of hanzi / latin letters / other characters and classifies them. */
    private fun tokenize(text: String): List<OcrToken> {
        val tokens = mutableListOf<OcrToken>()
        val current = StringBuilder()
        var currentClass = 0 // 0 = none, 1 = hanzi, 2 = latin, 3 = other
        fun flush() {
            if (current.isEmpty()) return
            val run = current.toString()
            val kind = when (currentClass) {
                1 -> OcrTokenKind.HANZI
                2 -> classifyLatinRun(run)
                else -> OcrTokenKind.OTHER
            }
            tokens.add(OcrToken(run, kind))
            current.clear()
        }
        for (char in text) {
            val charClass = when {
                isHanziChar(char) -> 1
                char.isLetter() -> 2
                else -> 3
            }
            if (charClass != currentClass) {
                flush()
                currentClass = charClass
            }
            current.append(char)
        }
        flush()
        return tokens
    }

    /**
     * Classifies a run of letters. A run is a confident pinyin syllable when its toneless
     * base is an exact inventory member, or when it carries a tone mark and is within edit
     * distance 1 of the inventory. Tone marks alone are not enough: French "café" or
     * Spanish "adiós" must not be mistaken for pinyin.
     */
    private fun classifyLatinRun(run: String): OcrTokenKind {
        if (run.length == 1) return OcrTokenKind.LATIN // single letters are too ambiguous
        val base = PinyinSyllables.tonelessBase(run)
        if (PinyinSyllables.isSyllable(base)) return OcrTokenKind.PINYIN_STRONG
        if (PinyinSyllables.hasToneMark(run) && PinyinSyllables.isNearSyllable(base)) {
            return OcrTokenKind.PINYIN_STRONG
        }
        return OcrTokenKind.LATIN
    }

    private fun isHanziChar(char: Char): Boolean {
        val code = char.code
        return code in 0x4E00..0x9FFF || // CJK Unified Ideographs
            code in 0x3400..0x4DBF || // Extension A
            code in 0xF900..0xFAFF || // Compatibility Ideographs
            code in 0x30000..0x3134F // Extension B and beyond
    }

    // -- Segmentation ----------------------------------------------------------

    /**
     * True when [run] can be split into inventory syllable bases, allowing the deletion of
     * up to one extra (OCR glitch) character per syllable. iOS Vision merges the spaces
     * between syllables of a printed pinyin annotation, so a run like "meihouwangchushi"
     * must be recognized as mei + hou + wang + chu + shi.
     *
     * Candidates are kept to at least two letters (exact bases) and three letters (glitch
     * candidates) so that degenerate single-character bases cannot glue English words into
     * a segmentable run. This is what keeps titles such as "lavender sheep" intact.
     *
     * Dynamic programming over positions of the run: dp[i] holds the minimum number of
     * deletions needed to cover the first i characters. All transitions consume at least
     * one character, so processing positions in ascending order is sufficient.
     */
    private fun segmentPinyinRun(run: String): Boolean {
        val budget = if (run.length < LONG_RUN_LENGTH) 1 else 2
        val dp = IntArray(run.length + 1) { Int.MAX_VALUE }
        dp[0] = 0
        for (i in 0 until run.length) {
            val used = dp[i]
            if (used > budget) continue
            // Exact base match: candidate of length 2..MAX_BASE_LEN. Bases shorter than
            // two letters (single-char interjection readings like "a", "e", "m", "n", "ng",
            // "o", "r") are degenerate and act as glue that lets English words segment;
            // requiring two characters drops them.
            val maxLen = minOf(MAX_BASE_LEN, run.length - i)
            for (len in 2..maxLen) {
                val base = PinyinSyllables.tonelessBase(run.substring(i, i + len))
                if (PinyinSyllables.isSyllable(base) && used < dp[i + len]) {
                    dp[i + len] = used
                }
            }
            // Glitch tolerance: delete one character from a candidate of length len+1, so
            // the candidate is at least three letters. Short glitch candidates (e.g. "ep"
            // -> "e") would otherwise let a one-letter base absorb stray letters and keep
            // an English word segmentable.
            if (used + 1 <= budget) {
                for (len in 2..MAX_BASE_LEN) {
                    val end = i + len + 1
                    if (end > run.length) break
                    if (isBaseWithOneCharDeleted(run.substring(i, end)) && used + 1 < dp[end]) {
                        dp[end] = used + 1
                    }
                }
            }
        }
        return dp[run.length] <= budget
    }

    /** True when deleting any single character of [candidate] yields an inventory base. */
    private fun isBaseWithOneCharDeleted(candidate: String): Boolean {
        for (skip in candidate.indices) {
            val sb = StringBuilder(candidate.length - 1)
            for (i in candidate.indices) {
                if (i != skip) sb.append(candidate[i])
            }
            if (PinyinSyllables.isSyllable(PinyinSyllables.tonelessBase(sb.toString()))) return true
        }
        return false
    }

    // -- Spatial evidence -------------------------------------------------------

    /**
     * A line has spatial evidence when its height is smaller than a nearby hanzi line's,
     * or when it vertically sits right next to one — the typical layout of printed pinyin
     * annotations above hanzi.
     */
    private fun computeSpatialEvidence(lines: List<ParsedLine>): BooleanArray {
        val result = BooleanArray(lines.size)
        val hanziHeights = lines.mapIndexedNotNull { index, line ->
            val hasHanzi = line.tokens.any { it.kind == OcrTokenKind.HANZI }
            if (!hasHanzi) null else lineHeight(line)?.let { it to index }
        }
        if (hanziHeights.isEmpty()) return result

        lines.forEachIndexed { index, line ->
            if (line.tokens.any { it.kind == OcrTokenKind.HANZI }) return@forEachIndexed
            val height = lineHeight(line) ?: return@forEachIndexed
            result[index] = hanziHeights.any { (hanziHeight, otherIndex) ->
                val gap = verticalGap(line, lines[otherIndex])
                val near = gap <= 2.0f * maxOf(height, hanziHeight)
                near && (height <= 0.9f * hanziHeight || gap <= 0.5f * minOf(height, hanziHeight))
            }
        }
        return result
    }

    private fun lineHeight(line: ParsedLine): Float? {
        val boxes = line.elements.mapNotNull { it.element.box }
        if (boxes.isEmpty()) return null
        val top = boxes.minOf { it.top }
        val bottom = boxes.maxOf { it.bottom }
        return bottom - top
    }

    private fun verticalGap(a: ParsedLine, b: ParsedLine): Float {
        val boxesA = a.elements.mapNotNull { it.element.box }
        val boxesB = b.elements.mapNotNull { it.element.box }
        if (boxesA.isEmpty() || boxesB.isEmpty()) return Float.MAX_VALUE
        val aTop = boxesA.minOf { it.top }
        val aBottom = boxesA.maxOf { it.bottom }
        val bTop = boxesB.minOf { it.top }
        val bBottom = boxesB.maxOf { it.bottom }
        return maxOf(0f, maxOf(aTop - bBottom, bTop - aBottom))
    }

    // -- NFC repair -------------------------------------------------------------

    /**
     * Repairs decomposed OCR output: a base vowel followed by a combining tone mark is
     * replaced by its precomposed form (e.g. "u" + U+030C -> "ǔ"). The table below was
     * generated with java.text.Normalizer (NFC) and covers a/e/i/o/u/ü in both cases.
     */
    private fun repairDecomposed(text: String): String {
        var needsRepair = false
        for (char in text) {
            if (char.code in 0x0300..0x030C) {
                needsRepair = true
                break
            }
        }
        if (!needsRepair) return text

        val sb = StringBuilder(text.length)
        var i = 0
        while (i < text.length) {
            val char = text[i]
            if (i + 1 < text.length) {
                val composed = NFC_COMPOSITION[char to text[i + 1]]
                if (composed != null) {
                    sb.append(composed)
                    i += 2
                    continue
                }
            }
            sb.append(char)
            i++
        }
        return sb.toString()
    }

    private val NFC_COMPOSITION: Map<Pair<Char, Char>, Char> by lazy {
        buildMap {
            // Lowercase
            put('a' to '\u0300', '\u00E0'); put('a' to '\u0301', '\u00E1')
            put('a' to '\u0304', '\u0101'); put('a' to '\u0308', '\u00E4')
            put('a' to '\u030C', '\u01CE')
            put('e' to '\u0300', '\u00E8'); put('e' to '\u0301', '\u00E9')
            put('e' to '\u0304', '\u0113'); put('e' to '\u0308', '\u00EB')
            put('e' to '\u030C', '\u011B')
            put('i' to '\u0300', '\u00EC'); put('i' to '\u0301', '\u00ED')
            put('i' to '\u0304', '\u012B'); put('i' to '\u0308', '\u00EF')
            put('i' to '\u030C', '\u01D0')
            put('o' to '\u0300', '\u00F2'); put('o' to '\u0301', '\u00F3')
            put('o' to '\u0304', '\u014D'); put('o' to '\u0308', '\u00F6')
            put('o' to '\u030C', '\u01D2')
            put('u' to '\u0300', '\u00F9'); put('u' to '\u0301', '\u00FA')
            put('u' to '\u0304', '\u016B'); put('u' to '\u0308', '\u00FC')
            put('u' to '\u030C', '\u01D4')
            put('\u00FC' to '\u0300', '\u01DC'); put('\u00FC' to '\u0301', '\u01D8')
            put('\u00FC' to '\u0304', '\u01D6'); put('\u00FC' to '\u030C', '\u01DA')
            // Uppercase
            put('A' to '\u0300', '\u00C0'); put('A' to '\u0301', '\u00C1')
            put('A' to '\u0304', '\u0100'); put('A' to '\u0308', '\u00C4')
            put('A' to '\u030C', '\u01CD')
            put('E' to '\u0300', '\u00C8'); put('E' to '\u0301', '\u00C9')
            put('E' to '\u0304', '\u0112'); put('E' to '\u0308', '\u00CB')
            put('E' to '\u030C', '\u011A')
            put('I' to '\u0300', '\u00CC'); put('I' to '\u0301', '\u00CD')
            put('I' to '\u0304', '\u012A'); put('I' to '\u0308', '\u00CF')
            put('I' to '\u030C', '\u01CF')
            put('O' to '\u0300', '\u00D2'); put('O' to '\u0301', '\u00D3')
            put('O' to '\u0304', '\u014C'); put('O' to '\u0308', '\u00D6')
            put('O' to '\u030C', '\u01D1')
            put('U' to '\u0300', '\u00D9'); put('U' to '\u0301', '\u00DA')
            put('U' to '\u0304', '\u016A'); put('U' to '\u0308', '\u00DC')
            put('U' to '\u030C', '\u01D3')
            put('\u00DC' to '\u0300', '\u01DB'); put('\u00DC' to '\u0301', '\u01D7')
            put('\u00DC' to '\u0304', '\u01D5'); put('\u00DC' to '\u030C', '\u01D9')
        }
    }

    // -- Flattening -------------------------------------------------------------

    /**
     * Joins element texts into one line: no space between two CJK-like characters (and no
     * double spaces), single space otherwise.
     */
    private fun flattenElements(texts: List<String>): String {
        val sb = StringBuilder()
        for (text in texts) {
            if (text.isEmpty()) continue
            if (sb.isEmpty()) {
                sb.append(text)
                continue
            }
            val previousEnd = sb.last()
            val nextStart = text.first()
            val glued = isCjkLike(previousEnd) && isCjkLike(nextStart)
            if (!glued && !previousEnd.isWhitespace() && !nextStart.isWhitespace()) {
                sb.append(' ')
            }
            sb.append(text)
        }
        return sb.toString()
    }

    /** CJK ideographs, CJK punctuation and fullwidth forms — characters that never take a space. */
    private fun isCjkLike(char: Char): Boolean {
        val code = char.code
        return code in 0x4E00..0x9FFF ||
            code in 0x3400..0x4DBF ||
            code in 0xF900..0xFAFF ||
            code in 0x30000..0x3134F ||
            code in 0x3000..0x303F || // CJK Symbols and Punctuation
            code in 0xFF00..0xFF60 // Halfwidth and Fullwidth Forms
    }
}