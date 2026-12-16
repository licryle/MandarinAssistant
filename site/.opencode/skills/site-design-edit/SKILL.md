---
name: Site Design Edit
description: Use when the user asks for visual or structural changes on the Mandarin Assistant marketing site — colors, typography, spacing, layout, sections, hero, images/videos/audio, adding or removing elements, CSS/JS tweaks. Design work is typically iterative: change, regenerate, preview, collect feedback, repeat.
---

# Site design edit

Design lives in `site/template.html` (the shared DOM for both locales) and
`site/assets/` (`css/site.css`, `js/animator.js`, fonts, images, audio).
Text content still lives only in `site/content/i18n.yaml` — never hardcode new
visible text into the template; add a `{{tag}}` and fill it in both locales in
the YAML (the orphan check in `check.py` fails otherwise). `site/public/` is
generated — never edit it.

## Rules

- **One template, both locales.** Any DOM/CSS change applies to EN and FR
  automatically; don't create locale-specific markup.
- **Generator slots stay generator-provided:** `{{meta.*}}`, `{{canonical}}`,
  `{{og_url}}`, `{{hreflang_links}}`, `{{ma_widgets}}`. Never hardcode their
  values or remove them from the head/widget blocks.
- **JSON-LD block** (the static `<script>` in `template.html`): substitution
  there is plain `{{tag}}` only. FAQ answers inside it use the
  generator-provided collapsed slots `faq_a1`–`faq_a7` (distinct from the HTML
  FAQ's `faq.aN`). Keep the block valid JSON when editing around those slots.
- **HTML tag balance** is validated by `check.py` — keep the DOM well-formed.
- Every new `{{tag}}` must exist as an `en:`/`fr:` leaf in `i18n.yaml`.

## Workflow (iterative — expect several rounds)

1. Understand the request; locate the section in `site/template.html` and, for
   styling, `site/assets/css/site.css` (or `site/assets/js/animator.js` for
   behavior).
2. Make the change.
3. Regenerate and verify (from the repo root):

   ```sh
   nix develop -c python3 site/scripts/generate.py
   nix develop -c python3 site/scripts/check.py
   nix develop -c python3 -m pytest site/tests -q
   ```

4. Preview with the `site-preview` skill and walk the user through the result.
   Repeat steps 2–4 until the user is satisfied.
5. Offer to publish (`site-publish` skill). Do not commit or push unless asked.