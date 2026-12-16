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
  check.yaml             optional checker config (CSS-report paths + ignores)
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
language list). Templates reference the routes through path-context tags
(`{{paths.domain}}`, `{{route.path}}`, `{{routes.N.hreflang}}`,
`{{locales.N}}`) unrolled like content arrays. Adding a locale = adding a route
here + adding its values to every leaf + adding matching template tag lines
(orphan and SEO checks enforce coverage).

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

ma_widgets:                  # word → pair; template unrolls the JSON blob
  ni-hao: { en: Hello, fr: Bonjour }
  cao-mei: { en: Strawberry, fr: Fraise }
```

Every key is a normal leaf or group; lists hold leaves indexed by position
(`feature_list.0`, `app_languages.0`). `app_languages` is a list of locale
leaves so each JSON-LD `inLanguage` array slot is tag-addressable:

```yaml
app_languages:
  - { en: en, fr: fr }
  - { en: fr, fr: en }
  - { en: es, fr: es }
  - { en: zh-Hans, fr: zh-Hans }
```

Adding/removing a list item is structural: it needs both a YAML entry and a
matching unrolled `{{...}}` tag line in `template.html`; `check.py`'s orphan
check fails if either side is missing.

## Template tags

`template.html` is the DOM with `{{tag}}` / `{{tag|filter}}` placeholders —
nothing is stripped from the output. One substitution engine fills them all;
tag names use dotted paths and may contain hyphens (`{{meta.title}}`,
`{{nav.locale.en_href}}`), numeric list indices (`{{feature_list.0}}`,
`{{ma_widgets.ni-hao}}`), or path-context roots (`{{paths.domain}}`,
`{{route.path}}`, `{{routes.0.hreflang}}`, `{{locales.1|json}}`).

- **Content tags** resolve to a route-locale leaf in i18n.yaml, selecting the
  current route's locale. A tag may occur more than once (the nav exists in
  desktop and mobile variants; FAQ answers feed both HTML and JSON-LD): every
  occurrence is replaced — one edit fixes all.
- **Path-context tags** come from `paths.yaml`, not content: `paths`, `routes`
  (indexed list), `route`, and `locales` (the route locales, current page's
  locale first).
- **Filters** are chainable: `|json` JSON-string-escapes a value
  (`json.dumps(..., ensure_ascii=False)`), `|collapse_ws` collapses whitespace
  to one line (for FAQ answers in JSON-LD). Example:
  `"text": {{faq.a3|collapse_ws|json}}`.
- **No loops in the engine; the template is already unrolled.** The full
  JSON-LD graph and the `<script id="ma-widgets">` JSON blob are static
  template text with one tag per array element / map entry:
  `{{feature_list.0|json}}`, `{{app_languages.2|json}}`,
  `{{locales.0|json}}`, `{{ma_widgets.ni-hao|json}}`,
  `{{faq.q1|json}}`, `{{faq.a1|collapse_ws|json}}`. Engine helpers for
  building JSON arrays, the widget blob, contact languages, or JSON-LD values
  do not exist.
- An unknown tag, unknown filter, tag that does not resolve to a leaf/scalar,
  or unfilled tag aborts generation — nothing half-substituted is written.

## generate.py

1. Read `paths.yaml`, `content/i18n.yaml`, `template.html`.
2. Per route: one substitution pass over every `{{tag}}` / `{{tag|filter}}` —
   content leaves selected by the route locale, path-context tags from
   paths.yaml, filters applied — and write `public/<out>`. No page-specific
   builders: the JSON-LD graph (`WebSite`, `SoftwareApplication`, `FAQPage`)
   and ma-widgets blob live in the template with ordinary tags, so FAQ text
   exists once per locale and HTML vs structured data cannot diverge.
3. Copy `assets/` verbatim into `public/`.
4. Write `public/sitemap.xml` from `paths.yaml` (all routes, including `/fr/`).

Deterministic, offline, fast (~16 MB asset copy).

## check.py

Blocking checks — fails fast with actionable messages (key name, route, file):

1. **Orphans, both directions:** template `{{tag}}`s ≡ i18n.yaml leaves
   (including list-indexed leaves); path-context tags must resolve to a scalar
   for every route.
2. **Parity:** every leaf carries a non-empty value for every route locale;
   any dict/list node that is not a valid route-locale leaf or group (missing
   a locale, wrong value type) is reported.
3. **Dry-run:** render each locale twice into memory (idempotent); if
   `public/` exists, byte-compare (staleness: content edited but not
   regenerated).
4. **Presence:** every leaf value appears in every locale's output; no
   leftover tags; every `application/json` and `application/ld+json` script
   block parses.
5. **Assets:** every `src`/`href` reference resolves to a file.
6. **SEO:** `hreflang` covers all routes; sitemap covers all routes; each
   page's canonical and `og:url` equal `domain + its own path`.
7. **HTML tag balance:** stdlib `HTMLParser` walk; void elements and
   self-closed SVG shapes handled.

Non-blocking: an orphan-CSS report both directions (CSS ↔ markup/JS). The
report is driven entirely by `site/check.yaml` (CSS/JS source paths, plus
ignore lists for Framer runtime classes — `framer-*`, `direction-*`, … — and
unstyled state markers / semantic hooks — `is-closed`, `analyse__widget`, …);
`check.py` itself contains no site-specific constants, and the report is
skipped when `check.yaml` is absent.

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

No test reads `template.html`: engine tests render a synthetic fixture
template with the same tag surface (arrays unrolled from the content shapes),
and the orphan-CSS report is tested against `check.yaml`-style configs in a
temp dir (source paths, ignore lists, skip when absent). The suite covers the
substitution engine (tag/filter parsing, list-index and path-context
resolution, unknown tag/filter and non-leaf errors, idempotency), rendered
JSON-LD/JSON values (single-source vs YAML, widget order, FAQ single-line), a
synthetic 3-locale fixture, checker internals (`TagBalanceParser`, leaf
collection incl. lists, parity/orphan validation, CSS/JS token extraction,
config-driven orphan-CSS report) and an end-to-end `check.main()` run against
the real sources.

## Migration acceptance criteria

- Extraction is diff-assisted (EN vs FR pages) but manually curated.
- The first generated output must be **byte-identical** to the currently
  committed pages (JSON-LD serializer must match the existing formatting;
  fallback: semantic equivalence + reviewed diff).
- Only after that, the SEO fixes (canonical/og:url, hreflang, sitemap,
  JSON-LD normalization) are the *sole* intentional differences.

## Risks

- JSON-LD formatting match (mitigation: semantic comparison fallback).
- Unrolled template arrays: adding a feature/widget/route/locale/FAQ item
  requires editing both the YAML and `template.html`; the orphan and SEO
  checks catch missing halves, `|json` escapes JSON strings.
- Word-span headings: translated values must preserve `<span>` structure or
  `animator.js` degrades.
- Hook not cloned across machines (mitigation: installer in flake shellHook).