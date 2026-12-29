package fr.berliat.hskwidget.core

import fr.berliat.pinyin4kot.HANZI_PINYIN_RAW

/**
 * Syllable inventory derived from [HANZI_PINYIN_RAW], used to classify OCR tokens as
 * plausible pinyin syllables (optionally with a tone number suffix).
 *
 * Bases are stored ü-normalized to v ("lü3" -> base "lv"), because OCR engines tend to
 * produce plain ASCII for ü. Matching accepts both the raw and the normalized form.
 */
object PinyinSyllables {

    /** Tone-numbered syllables as they appear in the reading database (e.g. "zhong1"). */
    private val toneNumbered: Set<String> by lazy {
        val result = mutableSetOf<String>()
        HANZI_PINYIN_RAW.splitToSequence('\n')
            .forEach { line ->
                val space = line.indexOf(' ')
                // Line format: "<hanzi> <tok1> <tok2> ..." — everything after the first space
                // holds the readings. If no space, the line has no readings.
                if (space < 0) return@forEach
                line.substring(space + 1).splitToSequence(' ')
                    .forEach { tok ->
                        if (isPinyinReading(tok)) result.add(tok)
                    }
            }
        result
    }

    /** Toneless syllable bases, ü replaced by v (e.g. "lv", "xue", "zhong"). */
    private val tonelessBases: Set<String> by lazy {
        toneNumbered.mapTo(mutableSetOf()) { it.dropLast(1).normalizeUmlaut() }
    }

    /** True if [token] matches the shape of a tone-numbered pinyin reading: [a-zü]+[0-5]. */
    private fun isPinyinReading(token: String): Boolean {
        if (token.length < 2 || token.length > 7) return false
        val last = token.last()
        if (last !in '1'..'5') return false
        return token.dropLast(1).all { it in 'a'..'z' || it == 'ü' || it == 'Ü' }
    }

    /** Maps OCR ü to the v convention used by this inventory. */
    private fun String.normalizeUmlaut(): String =
        if (this == "ü") "v" else this.replace('ü', 'v').replace('Ü', 'V')

    /**
     * True if [token] (lowercase letters only, no tone digit) is an exact member of the
     * toneless syllable inventory. Case-insensitive.
     */
    fun isSyllable(token: String): Boolean {
        val lower = token.lowercase()
        return lower in tonelessBases || lower.normalizeUmlaut() in tonelessBases
    }

    /**
     * True if [token] is within edit distance 1 of a known syllable base (insertion,
     * deletion or substitution). Single-letter tokens are excluded — too many false
     * positives (e.g. "a" collisions with English "a").
     */
    fun isNearSyllable(token: String): Boolean {
        if (token.length < 2) return false
        val lower = token.lowercase().normalizeUmlaut()
        if (lower in tonelessBases) return true
        // Check edit distance <= 1 against all bases of similar length.
        return tonelessBases.any { base ->
            kotlin.math.abs(base.length - lower.length) <= 1 && editDistanceAtMostOne(base, lower)
        }
    }

    /**
     * Edit distance check against a threshold of 1, early-exit. Returns true when the
     * distance between [a] and [b] is <= 1.
     */
    private fun editDistanceAtMostOne(a: String, b: String): Boolean {
        if (a == b) return true
        val la = a.length
        val lb = b.length
        if (kotlin.math.abs(la - lb) > 1) return false
        return when {
            la == lb -> {
                var diffs = 0
                for (i in 0 until la) {
                    if (a[i] != b[i]) {
                        diffs++
                        if (diffs > 1) return false
                    }
                }
                diffs == 1
            }
            la > lb -> isSubsequenceWithOneSkip(a, b) // a longer by 1
            else -> isSubsequenceWithOneSkip(b, a)
        }
    }

    /** True if [shorter] can be obtained from [longer] by deleting exactly one char (or they are equal after such a deletion). */
    private fun isSubsequenceWithOneSkip(longer: String, shorter: String): Boolean {
        var i = 0
        var j = 0
        var skipped = false
        while (i < longer.length && j < shorter.length) {
            if (longer[i] == shorter[j]) {
                i++
                j++
            } else {
                if (skipped) return false
                skipped = true
                i++
            }
        }
        // Remainder must be at most one char (the skip) — and if nothing was skipped,
        // lengths must be equal.
        return (longer.length - i) + (shorter.length - j) <= 1
    }

    /**
     * True if the token contains an explicit tone mark (diacritic), which is strong
     * evidence of printed pinyin rather than Latin text.
     */
    fun hasToneMark(token: String): Boolean = token.any { it in TONE_MARKED }

    /**
     * Strips tone diacritics from [token] and lowercases it, returning the plain base
     * form (e.g. "lǜ" -> "lü", "Zhōng" -> "zhong"). Raw combining marks are also removed.
     */
    fun tonelessBase(token: String): String {
        val sb = StringBuilder(token.length)
        for (c in token) {
            if (c in COMBINING_MARKS) continue
            sb.append(TONE_TO_BASE[c] ?: c)
        }
        return sb.toString().lowercase()
    }

    /** Combining diacritical marks used by pinyin tone marks. */
    private val COMBINING_MARKS = setOf('\u0300', '\u0301', '\u0304', '\u0308', '\u030C')

    /** Precomposed toned pinyin vowels mapped to their unaccented base. */
    private val TONE_TO_BASE = mapOf(
        'à' to 'a', 'á' to 'a', 'ā' to 'a', 'ä' to 'a', 'ǎ' to 'a',
        'è' to 'e', 'é' to 'e', 'ē' to 'e', 'ë' to 'e', 'ě' to 'e',
        'ì' to 'i', 'í' to 'i', 'ī' to 'i', 'ï' to 'i', 'ǐ' to 'i',
        'ò' to 'o', 'ó' to 'o', 'ō' to 'o', 'ö' to 'o', 'ǒ' to 'o',
        'ù' to 'u', 'ú' to 'u', 'ū' to 'u', 'ü' to 'ü', 'ǔ' to 'u',
        'ǖ' to 'ü', 'ǘ' to 'ü', 'ǚ' to 'ü', 'ǜ' to 'ü',
        'À' to 'A', 'Á' to 'A', 'Ā' to 'A', 'Ä' to 'A', 'Ǎ' to 'A',
        'È' to 'E', 'É' to 'E', 'Ē' to 'E', 'Ë' to 'E', 'Ě' to 'E',
        'Ì' to 'I', 'Í' to 'I', 'Ī' to 'I', 'Ï' to 'I', 'Ǐ' to 'I',
        'Ò' to 'O', 'Ó' to 'O', 'Ō' to 'O', 'Ö' to 'O', 'Ǒ' to 'O',
        'Ù' to 'U', 'Ú' to 'U', 'Ū' to 'U', 'Ü' to 'U', 'Ǔ' to 'U',
        'Ǜ' to 'ü', 'Ǘ' to 'ü', 'Ǖ' to 'ü', 'Ǚ' to 'ü',
    )

    /** Characters that are pinyin vowels carrying a tone diacritic. */
    private val TONE_MARKED = setOf(
        'ā', 'á', 'ǎ', 'à',
        'ē', 'é', 'ě', 'è',
        'ī', 'í', 'ǐ', 'ì',
        'ō', 'ó', 'ǒ', 'ò',
        'ū', 'ú', 'ǔ', 'ù',
        'ǖ', 'ǘ', 'ǚ', 'ǜ',
        'Ā', 'Á', 'Ǎ', 'À',
        'Ē', 'É', 'Ě', 'È',
        'Ī', 'Í', 'Ǐ', 'Ì',
        'Ō', 'Ó', 'Ǒ', 'Ò',
        'Ū', 'Ú', 'Ǔ', 'Ù',
        'Ǖ', 'Ǘ', 'Ǚ', 'Ǜ'
    )
}