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
- **Tags:** `{{tag}}` resolves dotted paths (`{{meta.title}}`), hyphens
  (`{{ma_widgets.ni-hao}}`), list indices (`{{feature_list.0|json}}`), and
  filters: `|json` and `|collapse_ws`. Path-context roots from `paths.yaml` —
  `{{paths.domain}}`, `{{route.path}}`, `{{routes.N.path}}`,
  `{{routes.N.hreflang}}`, `{{locales.N|json}}` — are generator-provided, not
  YAML leaves; never hardcode their values.
- **Arrays are unrolled in the template, no loops.** JSON-LD arrays
  (`{{feature_list.N|json}}`, `{{app_languages.N|json}}`), the
  `<script id="ma-widgets">` blob, hreflang links, and available-language
  lists are already-expanded `{{tag}}` lines. Adding/removing an item means
  editing the template lines AND the YAML lists together — keep both in sync.
- **JSON-LD block** (the static `<script>` in `template.html`): keep the block
  valid JSON when editing around the unrolled tags. FAQ answers use
  `{{faq.aN|collapse_ws|json}}` and questions `{{faq.qN|json}}` — the same
  YAML leaves as the HTML FAQ, so content edits touch only `i18n.yaml`.
- **Widget pinyin ids are contract:** `animator.js` reads the
  `ma_widgets.<pinyin-id>` keys; never rename or remove an id.
- **HTML tag balance** is validated by `check.py` — keep the DOM well-formed.
- **Orphan-CSS report** (non-blocking, driven by `site/check.yaml`): a CSS
  class nothing uses, or a markup/JS class with no rule, warns. Runtime-class
  and unstyled-hook ignore lists live in `check.yaml` — add entries there,
  never constants in `check.py`.
- Every new content `{{tag}}` must exist as an `en:`/`fr:` leaf in
  `i18n.yaml` (the orphan check fails otherwise).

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