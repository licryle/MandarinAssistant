---
name: Site Content Edit
description: Use when the user asks to change wording or text on the Mandarin Assistant marketing site (mandarinassistant.com) — titles, taglines, paragraphs, FAQ questions/answers, meta descriptions, testimonials, feature blurbs, widget word pairs — when only text is affected and the layout/design stays the same.
---

# Site content edit (text only)

The site is generated from a single bilingual source. For text-only changes,
touch **only `site/content/i18n.yaml`**. Never touch `site/template.html`,
`site/assets/`, `site/paths.yaml`, or `site/public/` (generated output,
gitignored — never edit or commit it).

## Workflow

1. **Find the copy.** Grep `site/content/i18n.yaml` for the current English or
   French text to locate its key (e.g. `meta.title`, `faq.a1`, `app_description`,
   `ma_widgets.ni-hao`).
2. **Edit both locales.** Every leaf is an `en:` / `fr:` pair. If the user only
   supplied one language, write the other yourself in natural, tone-matching
   French/English. `check.py` parity fails if a locale is missing or the two
   structures diverge.
3. **Respect the single-source rules:**
   - FAQ: `faq.q1`–`q7` / `faq.a1`–`a7` feed BOTH the HTML FAQ section and the
     JSON-LD `FAQPage` block (the template repeats each leaf with `|json` /
     `|collapse_ws|json` filters). One edit updates both — never hand-edit the
     JSON-LD in `template.html` for content changes. Keep the `q1`–`q7` /
     `a1`–`a7` key names: the template's unrolled tags reference them by index.
   - `ma_widgets`: edit the YAML word pairs under their pinyin ids
     (`ma_widgets.ni-hao` etc.); the template tags them plainly for visible
     text and with `|json` inside the `<script id="ma-widgets">` blob. The
     pinyin ids are consumed by `animator.js` — never rename or remove them.
   - Pure text edits must not restructure list keys (`feature_list`,
     `app_languages`). The template carries unrolled `{{feature_list.N|json}}`
     / `{{app_languages.N|json}}` lines, so adding/removing items means
     editing template + YAML together — that's a structural change
     (`site-design-edit` skill); let `check.py` errors guide you.
4. **Match the YAML style.** Double-quoted scalars (quote anything containing
   `:` or starting with a special character); `|-2` block scalars for
   multi-line values; consistent indentation.
5. **Regenerate and verify** (from the repo root):

   ```sh
   nix develop -c python3 site/scripts/generate.py
   nix develop -c python3 site/scripts/check.py
   nix develop -c python3 -m pytest site/tests -q
   ```

   `nix develop -c` is required on NixOS; if a direnv/dev shell is already
   active, plain `python3` works.
6. **Report** which keys changed in both locales, then offer to preview
   (`site-preview` skill) or publish (`site-publish` skill). Do not commit or
   push unless asked.