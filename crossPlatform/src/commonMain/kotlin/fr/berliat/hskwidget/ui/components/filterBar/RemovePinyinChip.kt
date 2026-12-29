package fr.berliat.hskwidget.ui.components.filterBar

import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import fr.berliat.hskwidget.Res
import fr.berliat.hskwidget.ocr_display_remove_pinyin
import org.jetbrains.compose.resources.stringResource
import org.jetbrains.compose.ui.tooling.preview.Preview
import fr.berliat.hskwidget.ui.theme.AppTheme

/**
 * Toggles removal of printed pinyin annotations from OCR results. When enabled, OCR strips
 * confident pinyin syllables printed above hanzi (children's books) instead of mixing them
 * into the recognized text.
 */
@Composable
fun RemovePinyinChip(
    selected: Boolean,
    onToggle: (Boolean) -> Unit,
    modifier: Modifier = Modifier
) {
    FilterChip(
        selected = selected,
        onClick = { onToggle(!selected) },
        shape = RoundedCornerShape(50),
        modifier = modifier.padding(end = 8.dp),
        label = {
            Text(
                text = stringResource(Res.string.ocr_display_remove_pinyin),
                style = MaterialTheme.typography.bodyMedium
            )
        }
    )
}

@Preview
@Composable
fun RemovePinyinChipPreview() {
    AppTheme {
        RemovePinyinChip(selected = true, onToggle = {})
    }
}