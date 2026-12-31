package fr.berliat.hskwidget.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Build an OCR element with a pixel bounding box (top-left origin), like ML Kit. */
private fun el(text: String, left: Int, top: Int, right: Int, bottom: Int) =
    OcrElement(text, OcrBox(left.toFloat(), top.toFloat(), right.toFloat(), bottom.toFloat()))

/** A hanzi line: 60px tall starting at [top]. */
private fun hanziLine(text: String, top: Int, height: Int = 60, left: Int = 100, right: Int = 600) =
    listOf(el(text, left, top, right, top + height))

/** A pinyin line: 25px tall starting at [top]. */
private fun pinyinLine(text: String, top: Int, height: Int = 25, left: Int = 100, right: Int = 600) =
    listOf(el(text, left, top, right, top + height))

class OcrPinyinStripperTest {

    // ---------- element stripping (mixed lines) ----------

    @Test
    fun stripsPinyinElementsFromMixedLine() {
        // Glued printed pinyin "xi you" next to hanzi 西游记 on one OCR line.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("xi", 100, 10, 160, 35),
                    el("you", 165, 10, 250, 35),
                    el("西游记", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("西游记", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsToneMarkedPinyinFromMixedLine() {
        val lines = listOf(
            OcrLine(
                listOf(
                    el("hǎo", 100, 10, 180, 35),
                    el("好", 100, 50, 300, 110),
                )
            )
        )
        assertEquals("好", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsPinyinWithUmlautFromMixedLine() {
        // "lǜ" (ü + fourth tone) above hanzi 绿.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("l\u01DC", 100, 10, 160, 35),
                    el("绿", 100, 50, 300, 110),
                )
            )
        )
        assertEquals("绿", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun keepsEnglishElementInMixedLine() {
        // The English word "cat" must survive even though pinyin "ma" is present.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("ma", 100, 10, 150, 35),
                    el("cat", 160, 10, 260, 35),
                    el("猫", 100, 50, 300, 110),
                )
            )
        )
        assertEquals("cat 猫", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    // ---------- whole-line verdicts ----------

    @Test
    fun stripsStandalonePinyinLineAboveHanzi() {
        val lines = listOf(
            OcrLine(pinyinLine("xī yóu jì", 10)),
            OcrLine(hanziLine("西游记", 50)),
        )
        assertEquals("西游记", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsToneMarkedPinyinLineWithoutSpatialEvidence() {
        // No hanzi anywhere, but the tone mark is strong enough evidence on its own.
        val lines = listOf(OcrLine(pinyinLine("nǐ hǎo", 10)))
        assertEquals("", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun keepsEnglishTitleLineNextToHanzi() {
        // "Journey to the West" must survive. "to"/"the" are fuzzy near-syllables and get
        // upgraded to WEAK on this spatial-evidence line, but with no STRONG token the line
        // is never stripped.
        val lines = listOf(
            OcrLine(listOf(el("Journey to the West", 50, 20, 400, 60))),
            OcrLine(hanziLine("西游记", 100)),
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = true)
        assertTrue("Journey to the West" in result)
        assertTrue("西游记" in result)
    }

    @Test
    fun keepsFrenchWordWithToneMark() {
        // café carries a tone mark but its base is not a syllable, so it stays LATIN.
        val lines = listOf(
            OcrLine(pinyinLine("café", 10)),
            OcrLine(hanziLine("猫", 50)),
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = true)
        assertTrue("café" in result)
        assertTrue("猫" in result)
    }

    @Test
    fun keepsLineWithNoLetterTokens() {
        val lines = listOf(
            OcrLine(listOf(el("123", 50, 10, 150, 40))),
            OcrLine(hanziLine("猫", 50)),
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = true)
        assertTrue("123" in result)
        assertTrue("猫" in result)
    }

    @Test
    fun keepsSingleLetterTokens() {
        // Single letters are too ambiguous to ever be treated as pinyin.
        val lines = listOf(
            OcrLine(listOf(el("a b c", 50, 10, 200, 40))),
            OcrLine(hanziLine("猫", 50)),
        )
        assertTrue("a b c" in OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun passthroughWhenRemovePinyinDisabled() {
        val lines = listOf(
            OcrLine(pinyinLine("nǐ hǎo", 10)),
            OcrLine(hanziLine("你好", 50)),
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = false)
        assertTrue("nǐ hǎo" in result)
        assertTrue("你好" in result)
    }

    // ---------- iOS Vision merged observations ----------

    @Test
    fun stripsMergedPinyinRunAboveHanzi() {
        // Vision merges "měi hòu wáng chū shì" into one observation without spaces.
        val lines = listOf(
            OcrLine(pinyinLine("meihouwangchushi", 10)),
            OcrLine(hanziLine("美猴王出世", 50)),
        )
        assertEquals("美猴王出世", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsMergedPinyinRunWithOcrGlitchAboveHanzi() {
        // Real device output: a stray "h" got merged into the run (OCR glitch on the
        // "wang|chù" boundary). One deleted character must still segment cleanly.
        val lines = listOf(
            OcrLine(pinyinLine("meihouwanghchushi", 10)),
            OcrLine(hanziLine("美猴王出世", 50)),
        )
        assertEquals("美猴王出世", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsToneMarkedMergedRunWithoutSpatialEvidence() {
        // No hanzi anywhere and no boxes to reason about: the tone marks inside the run
        // are the only evidence, and they must be enough.
        val lines = listOf(OcrLine(pinyinLine("nǐhǎoshìjiè", 10)))
        assertEquals("", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun keepsMergedRunWithoutAnyEvidence() {
        // No spatial evidence, no hanzi, no tone marks: the run is kept.
        val lines = listOf(OcrLine(pinyinLine("meihouwangchushi", 10)))
        assertEquals("meihouwangchushi", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsPinyinMergedIntoHanziObservation() {
        // Vision put the pinyin and the hanzi in the same observation.
        val lines = listOf(
            OcrLine(listOf(el("meihouwangchushi美猴王出世", 100, 50, 600, 110))),
        )
        assertEquals("美猴王出世", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsToneMarkedPinyinMergedIntoHanziObservation() {
        val lines = listOf(
            OcrLine(listOf(el("měihóuwángchūshì美猴王出世", 100, 50, 600, 110))),
        )
        assertEquals("美猴王出世", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun keepsLongEnglishWordNextToHanzi() {
        // "Adventures" (10 letters) does not segment into inventory syllables within the
        // skip budget, so it survives even with spatial evidence.
        val lines = listOf(
            OcrLine(listOf(el("Adventures", 50, 20, 400, 60))),
            OcrLine(hanziLine("西游记", 100)),
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = true)
        assertTrue("Adventures" in result)
        assertTrue("西游记" in result)
    }

    @Test
    fun keepsEnglishTitleNextToHanziWhenSegmentationTightened() {
        // Regression (reported on device): "lavender" (8 letters) used to segment into
        // inventory syllables through degenerate one-letter bases (a, e, m, n, ng, o, r —
        // interjection readings), so an English title on a line that also carries hanzi was
        // mistaken for printed pinyin and stripped. Requiring two-letter exact bases and
        // three-letter glitch candidates makes the run non-segmentable, so the title lives.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("lavender sheep", 50, 10, 400, 35),
                    el("薰衣草", 50, 50, 600, 110),
                )
            )
        )
        val result = OcrPinyinStripper.process(lines, removePinyin = true)
        assertTrue("lavender sheep" in result)
        assertTrue("薰衣草" in result)
    }

    @Test
    fun keepsShortEnglishInsideHanziElement() {
        // "banana" is below the segmentation threshold: the element is kept whole.
        val lines = listOf(
            OcrLine(listOf(el("香蕉banana", 100, 50, 600, 110))),
        )
        assertEquals("香蕉banana", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    // ---------- iOS Vision log scenarios (merged pinyin + hanzi lines) ----------

    @Test
    fun stripsMergedLineWithSubstitutionErrorRun() {
        // Real device log: Vision merged the printed pinyin "mei hou wang chu shi" into
        // one element, mangling the tone-marked vowel of "chū" into "chd". The run no
        // longer segments, but the element is still a pinyin majority (shi is STRONG),
        // so it must be dropped while the hanzi observation on the same line is kept.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("meihouwangchd shi", 100, 10, 400, 35),
                    el("美猴王出世", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("美猴王出世", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsMergedLineWithShortUnsegmentableRun() {
        // Real device log: "gun chu" merged into "gunchi" (6 letters, below the
        // segmentation threshold). The element is a pinyin majority, so it is dropped.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("beng lie cong shi tou zhong gunchi yi ge luan", 100, 10, 500, 35),
                    el("猴子", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("猴子", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsMergedLineWithToneMangledVowels() {
        // Real device log: tone-marked vowels mangled at edit distance 1 (tiān -> tion),
        // and a merged annotation "shan zhong" arriving as one run. The line carries
        // hanzi, so the annotation hypothesis holds and the majority-pinyin element is
        // dropped.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("tion he shanzhong de dong wu yi qi wan le", 100, 10, 500, 35),
                    el("动物", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("动物", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsStandaloneSegmentableRunOnHanziLine() {
        // Real device log: a lone element "shanzhong" (shan + zhong merged, no spaces)
        // on a line that also carries hanzi. The run segments into inventory syllables,
        // and hanzi on the same line is evidence enough to upgrade it to STRONG.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("shanzhong", 100, 10, 300, 35),
                    el("山", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("山", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun stripsMergedElementWithSubstitutionErrorTokens() {
        // Real device log: substitution errors (páo -> pdo, zǎo -> zdo, ...) mixed with
        // confident syllables. The element is a pinyin majority with at least one STRONG
        // token, so it is dropped even though some tokens are unrecognized Latin.
        val lines = listOf(
            OcrLine(
                listOf(
                    el("mao shi pdo zdo", 100, 10, 400, 35),
                    el("猫", 100, 50, 600, 110),
                )
            )
        )
        assertEquals("猫", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    // ---------- NFC repair ----------

    @Test
    fun repairsDecomposedToneMarks() {
        // "h" + "a" + U+030C (combining caron) + "o" should be repaired to "hǎo" then stripped.
        val decomposed = "ha\u030Co"
        val lines = listOf(
            OcrLine(listOf(el(decomposed, 100, 10, 200, 35), el("好", 100, 50, 300, 110))),
        )
        assertEquals("好", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    // ---------- flattening / grouping ----------

    @Test
    fun cjkAwareFlattening() {
        val lines = listOf(
            OcrLine(listOf(el("你", 100, 10, 160, 70), el("好", 160, 10, 220, 70))),
            OcrLine(listOf(el("hello", 50, 90, 130, 120), el("world", 130, 90, 220, 120))),
        )
        // CJK characters glue without a space; latin words take a single space; lines join
        // with a newline.
        assertEquals("你好\nhello world", OcrPinyinStripper.process(lines, removePinyin = true))
    }

    @Test
    fun groupIntoLinesGroupsByRowAndSortsLeftToRight() {
        val elements = listOf(
            OcrElement("right", OcrBox(100f, 10f, 160f, 40f)),
            OcrElement("left", OcrBox(50f, 10f, 90f, 40f)),
            OcrElement("next", OcrBox(50f, 100f, 90f, 130f)),
        )
        val lines = OcrPinyinStripper.groupIntoLines(elements)
        assertEquals(2, lines.size)
        assertEquals(listOf("left", "right"), lines[0].elements.map { it.text })
        assertEquals(listOf("next"), lines[1].elements.map { it.text })
    }

    // ---------- PinyinSyllables sanity ----------

    @Test
    fun syllableInventorySanity() {
        assertTrue(PinyinSyllables.isSyllable("ma"))
        assertTrue(PinyinSyllables.isSyllable("mao"))
        assertTrue(PinyinSyllables.isSyllable("gui"))
        assertTrue(PinyinSyllables.isSyllable("lv"))   // ü normalized to v
        assertTrue(PinyinSyllables.isSyllable("lü"))   // raw ü also accepted
        assertFalse(PinyinSyllables.isSyllable("cafe"))
        assertFalse(PinyinSyllables.isSyllable("journey"))
        assertFalse(PinyinSyllables.isSyllable("the"))

        // Tone-marked French/Spanish words must NOT be near-syllables.
        assertFalse(PinyinSyllables.isNearSyllable("cafe"))
        assertFalse(PinyinSyllables.isNearSyllable("journey"))
        // Single-letter tokens are excluded from fuzzy matching.
        assertFalse(PinyinSyllables.isNearSyllable("a"))
        // Common English words can be fuzzy near-syllables — exactly why whole-line
        // stripping requires at least one STRONG token.
        assertTrue(PinyinSyllables.isNearSyllable("the"))

        assertTrue(PinyinSyllables.hasToneMark("hǎo"))
        assertFalse(PinyinSyllables.hasToneMark("hao"))
        assertEquals("zhong", PinyinSyllables.tonelessBase("Zhōng"))
    }
}