# Site i18n generation — design

## Problem

The site has two language pages — EN (`/`) and FR (`/fr/`) — that are hand-maintained
copies of the same DOM. They differ only in content (~424 lines out of ~2 960).
Manual duplication has already produced real drift bugs:

- FR page `canonical` and `og:url` point to `https://mandarinassistant.com/` (root)
  instead of `/fr/` — Google may treat the FR page as a duplicate of EN.
- No `hreflang` alternates on either page.
- `sitemap.xml` lists only `/`; `/fr/` is missing.
- EN JSON-LD typo ("Offline factionality"); `availableLanguages` order differs
  between the two files.
- FAQ content is duplicated *within each file*: the HTML section and the JSON-LD
  `FAQPage` block can diverge independently.

## Goals

- One source of truth for the DOM; per-locale content in a single file.
- Locale parity guaranteed *structurally*, not by cross-file checks.
- Generation + validation so no drift can survive a commit or a deploy.
- Regenerated output proven byte-identical to the current pages before any
  intentional change (zero visual regression).

## Non-goals (for now)

- `download.html`, `robots.txt`, `llms.txt` stay hand-written and are copied
  verbatim into the output.
- No runtime i18n; these remain static, per-route pages.

## Layout

```
site/
  template.html          shared DOM with {{tag}} placeholders
  paths.yaml             route ↔ locale mapping + domain
  content/
    i18n.yaml            ALL localized content, keyed by tag
  scripts/
    generate.py          renders public/ from template + content + assets
    check.py             validation (pre-commit hook + CI)
    install-hooks.sh     idempotent pre-commit installer (called by flake shellHook)
  tests/                 pytest suite (run by the pre-commit hook + CI)
  assets/                static files, copied verbatim into public/
    css/ js/ images/ audio/ fonts/
    download.html robots.txt llms.txt
  public/                build output — gitignored
```

Deployment: the Pages workflow runs `generate.py` + `check.py` and uploads
`./site/public` (instead of `./site`). Nothing generated or source-side is
published outside `public/`.

## paths.yaml

```yaml
domain: https://mandarinassistant.com
routes:
  - path: /
    locale: en
    out: index.html
  - path: /fr/
    locale: fr
    out: fr/index.html
```

Everything route-related is derived from this file: output paths, per-route
`canonical`/`og:url`, `hreflang` alternates, `sitemap.xml`, and the content
language set itself (`generate.locales(paths)` — the pipeline has no built-in
language list). Adding a locale = adding a route here + adding its content
keys.

## content/i18n.yaml — one file, per-key language map

Each tag carries one value per route locale (`en:` / `fr:` on this site), so
parity is a property of the file itself: a key missing a language is a
malformed key, caught by `check.py` without comparing two files. Trade-off
accepted: the file is ~2× larger and concurrent edits to different keys can
conflict (fine for a solo maintainer).

Every translatable leaf is keyed by exactly the route locales of `paths.yaml`
(here an `en:`/`fr:` pair of strings) — one shape everywhere, no attribute
maps, no shape heuristics. Attribute names live in
the template (`alt="{{tag}}"`, `href="{{tag}}"`), values may contain inline
HTML, and word-span headings keep their `<span>` structure (animator.js
animates every `.framer-text` span, so the spans must survive translation).

```yaml
# body copy and attributes share one shape
arialabelnext_word:
  en: Next word
  fr: Mot suivant

# groups keep the file readable; leaves stay strictly en:/fr:
meta:                        # feeds the <head> and the JSON-LD graph
  title:
    en: Mandarin Assistant HSK — offline Chinese dictionary …
    fr: Mandarin Assistant HSK — dictionnaire chinois hors ligne …
  description: { en: …, fr: … }
  og_locale: { en: en_US, fr: fr_FR }

faq:                         # q1..q7 / a1..a7; one source per locale —
  q1:                        # HTML renders verbatim, JSON-LD collapses answers
    en: Can I use Mandarin Assistant offline?
    fr: Puis-je utiliser Mandarin Assistant hors ligne ?
  a1:
    en: |
      Yes. Mandarin Assistant works quickly and offline…
    fr: |
      Oui. Mandarin Assistant fonctionne hors ligne…

nav:
  locale:                    # the two locale-switch anchors (href + class)
    en_href: { en: "#", fr: / }
    en_class: { en: "locale-switch__option locale-switch__option--active",
                fr: locale-switch__option }
    fr_href: { en: /fr/, fr: "#" }
    fr_class: { en: locale-switch__option,
                 fr: "locale-switch__option locale-switch__option--active" }

ma_widgets:                  # word → pair; the generator emits the JSON blob
  ni-hao: { en: Hello, fr: Bonjour }
  cao-mei: { en: Strawberry, fr: Fraise }
```

Generator-consumed keys have no template tag of their own; `check.py` exempts
them from the orphan check and validates them field-by-field instead:
`feature_list` (list → JSON-LD featureList), `app_languages` (per-locale lists →
JSON-LD inLanguage), `app_description` (JSON-LD description).

## Template tags

`template.html` is the DOM with `{{tag}}` placeholders — nothing is stripped
from the output. One substitution engine fills them all; tag names may contain
dots and hyphens (`{{meta.title}}`, `{{nav.locale.en_href}}`).

- **Content tags** resolve to an `en:`/`fr:` leaf in i18n.yaml. A tag may occur
  more than once (the nav exists in desktop and mobile variants): every
  occurrence is replaced — one edit fixes both.
- **Generator tags** come from the pipeline, not from content:
  `{{canonical}}`, `{{og_url}}`, `{{hreflang_links}}` (paths.yaml + route),
  `{{jsonld}}` (the JSON-LD graph), `{{ma_widgets}}` (the word JSON blob).
- An unknown tag or a tag that does not resolve to a leaf aborts generation;
  unfilled tags abort it too — nothing half-substituted can be written.

## generate.py

1. Read `paths.yaml`, `content/i18n.yaml`, `template.html`.
2. Per route: one substitution pass over every `{{tag}}` — generator tags from
   paths.yaml / the JSON-LD builder / the ma_widgets JSON builder, content
   tags from i18n.yaml — and write `public/<out>`. The JSON-LD graph
   (`WebSite`, `SoftwareApplication`, `FAQPage`) is built from the same keys
   the HTML renders, so FAQ text exists once per locale and HTML vs structured
   data cannot diverge.
3. Copy `assets/` verbatim into `public/`.
4. Write `public/sitemap.xml` from `paths.yaml` (all routes, including `/fr/`).

Deterministic, offline, fast (~16 MB asset copy).

## check.py

Blocking checks — fails fast with actionable messages (key name, route, file):

1. **Orphans, both directions:** template `{{tag}}`s ≡ i18n.yaml leaves
   (generator-consumed keys exempt, validated separately instead).
2. **Parity:** every leaf carries non-empty `en:` and `fr:`; `feature_list`,
   `app_languages`, `app_description`, `ma_widgets` checked field-by-field.
3. **Dry-run:** render each locale twice into memory (idempotent); if
   `public/` exists, byte-compare (staleness: content edited but not
   regenerated).
4. **Presence:** every leaf value appears in the output; no leftover tags;
   the ma_widgets blob parses and matches the YAML; JSON-LD FAQ/features/
   description/inLanguage match the sources.
5. **Assets:** every `src`/`href` reference resolves to a file.
6. **SEO:** JSON-LD parses as JSON; `hreflang` covers all routes; sitemap
   covers all routes; each page's canonical equals `domain + its own path`.
7. **HTML tag balance:** stdlib `HTMLParser` walk; void elements and
   self-closed SVG shapes handled.

Non-blocking: an orphan-CSS report both directions (CSS ↔ markup/JS), with
ignore lists for Framer runtime classes (`framer-*`, `direction-*`, …) and
unstyled state markers / semantic hooks (`is-closed`, `analyse__widget`, …).

## CI (`.github/workflows/static.yml`)

checkout → setup Python → `pip install pyyaml pytest` → `generate.py` →
`check.py` → `pytest site/tests` → upload `./site/public`. A broken,
orphaned, or failing build cannot deploy.

## Pre-commit hook & tests

`scripts/install-hooks.sh` (idempotent; invoked from the root flake `shellHook`,
since hooks are not cloned) installs `.git/hooks/pre-commit`, which runs
`check.py` and then the pytest suite (`site/tests/`) whenever `site/` is
staged. Python + pytest live in the **root** devShell (not a nested site
flake) so the hook works from any commit location.

The suite covers the substitution engine (tag regex, unknown/non-leaf tag
errors, idempotency), the widget/JSON-LD builders (JSON round-trip, FAQ
single-source), checker internals (`TagBalanceParser`, leaf collection,
CSS/JS token extraction, orphan-CSS regression) and an end-to-end
`check.main()` run.

## Migration acceptance criteria

- Extraction is diff-assisted (EN vs FR pages) but manually curated.
- The first generated output must be **byte-identical** to the currently
  committed pages (JSON-LD serializer must match the existing formatting;
  fallback: semantic equivalence + reviewed diff).
- Only after that, the SEO fixes (canonical/og:url, hreflang, sitemap,
  JSON-LD normalization) are the *sole* intentional differences.

## Risks

- JSON-LD formatting match (mitigation: semantic comparison fallback).
- Word-span headings: translated values must preserve `<span>` structure or
  `animator.js` degrades.
- Hook not cloned across machines (mitigation: installer in flake shellHook).