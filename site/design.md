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
  template.html          shared DOM, marked with data-i18n / {{slot}} placeholders
  paths.yaml             route ↔ locale mapping + domain
  content/
    i18n.yaml            ALL localized content, keyed by placeholder
  scripts/
    generate.py          renders public/ from template + content + assets
    check.py             validation (pre-commit hook + CI)
    install-hooks.sh     idempotent pre-commit installer (called by flake shellHook)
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
`canonical`/`og:url`, `hreflang` alternates, and `sitemap.xml`. Adding a locale
= adding a route here + adding its content keys.

## content/i18n.yaml — one file, per-key language map

Each placeholder carries its own `en:` / `fr:` values, so parity is a property of
the file itself: a key missing a language is a malformed key, caught by `check.py`
without comparing two files. Trade-off accepted: the file is ~2× larger and
concurrent edits to different keys can conflict (fine for a solo maintainer).

Three value forms:

```yaml
# 1) plain text (or inline HTML) → replaces the element's inner HTML
nav.link.revise:
  en: Review
  fr: Réviser

# 2) attribute map → sets each attribute on the marked element
hero.image:
  en: { src: /images/reviews/review-8.webp, alt: "" }
  fr: { src: /images/fr/screenshot-2.png, alt: "" }

# 3) html block → replaces inner HTML wholesale.
#    Headings keep their per-word <span>s: animator.js animates every
#    .framer-text span, so the span structure must survive translation.
hero.title:
  en: |
    <span>Mandarin</span> <span>assistant,</span> <span>your</span> <span>pocket</span> <span>dictionnaire.</span>
  fr: |
    <span>L'assistant</span> <span>mandarin,</span> <span>votre</span> <span>dictionnaire</span> <span>de</span> <span>poche.</span>
```

Structured sections feed the head and the JSON-LD:

```yaml
meta:
  title:
    en: Mandarin Assistant HSK — offline Chinese dictionary …
    fr: Mandarin Assistant HSK — dictionnaire chinois hors ligne …
  description: { en: …, fr: … }
  og_locale:  { en: en_US, fr: fr_FR }

faq:                       # q1..qN / a1..aN; one source per locale —
  q1:                      # HTML renders verbatim, JSON-LD collapses answers
    en: Can I use Mandarin Assistant offline?
    fr: Puis-je utiliser Mandarin Assistant hors ligne ?
  a1:
    en: |
      Yes. Mandarin Assistant works quickly and offline…
    fr: |
      Oui. Mandarin Assistant fonctionne hors ligne…

features:                  # list; feeds JSON-LD keywords
  - en: Chinese-English dictionary
    fr: Dictionnaire chinois-français
```

Convention: flat dotted keys for one-off injections (`nav.link.revise`), nested
sections for structured data (`meta`, `faq`, `features`).

## Template markers

`template.html` is the current DOM, byte-preserved except for markers:

- **Body: `data-i18n="key"`** on an element.
  - text/html value → replace inner HTML.
  - attribute-map value → set each attribute (`src`, `alt`, `href`, …).
  - A key may occur more than once (the nav exists in desktop and mobile
    variants): one key, every occurrence replaced — one edit fixes both.
- **Head: `{{slot}}` placeholders** (the head is mostly static + slots, which
  avoids attribute-injection edge cases on `<meta>`):
  `{{title}}`, `{{description}}`, `{{canonical}}`, `{{og_url}}`, `{{og_locale}}`,
  `{{og_title}}`, `{{og_description}}`, `{{og_image_alt}}`, `{{twitter_*}}`,
  `{{hreflang_links}}`,
  `{{jsonld}}`, and the `lang` attribute on `<html>`.
- Markers and slots are stripped/substituted in the output; `data-i18n` never
  leaks into published HTML.

## generate.py

1. Read `paths.yaml`, `content/i18n.yaml`, `template.html`.
2. Per route: fill head slots, inject body markers, compose the JSON-LD graph
   (`WebSite`, `SoftwareApplication`, `FAQPage`) from `meta:` + `features:` +
   `faq:` — FAQ text exists once per locale, HTML and structured data cannot
   diverge — add `hreflang` alternates for all routes, strip markers,
   write `public/<out>`.
3. Copy `assets/` verbatim into `public/`.
4. Write `public/sitemap.xml` from `paths.yaml` (all routes, including `/fr/`).

Deterministic, offline, fast (~16 MB asset copy).

## check.py

1. **Orphans, both directions:** template keys ≡ i18n.yaml keys.
2. **Parity:** every key carries every locale declared in `paths.yaml`,
   non-empty; `features` items and `app_languages` lists aligned across locales.
3. **Dry-run:** generate into a temp dir; if `public/` exists, byte-compare
   (staleness: content edited but not regenerated); generate twice → idempotent.
4. **Presence:** every injected value actually appears in the output; no
   leftover markers or `{{slots}}`.
5. **Assets:** every `src`/asset reference resolves to a file.
6. **SEO:** JSON-LD parses as JSON; `hreflang` covers all routes; sitemap covers
   all routes; each page's canonical equals `domain + its own path`.

Fails fast with actionable messages (key name, route, file).

## CI (`.github/workflows/static.yml`)

checkout → setup Python → `pip install pyyaml` → `generate.py` → `check.py` →
upload `./site/public`. A broken or orphaned build cannot deploy.

## Pre-commit hook

`scripts/install-hooks.sh` (idempotent; invoked from the root flake `shellHook`,
since hooks are not cloned) installs `.git/hooks/pre-commit`, which runs
`check.py`. Python lives in the **root** devShell (not a nested site flake) so the
hook works from any commit location.

## Migration acceptance criteria

- Extraction is diff-assisted (EN vs FR pages) but manually curated.
- The first generated output must be **byte-identical** to the currently
  committed pages (JSON-LD serializer must match the existing formatting;
  fallback: semantic equivalence + reviewed diff).
- Only after that, the SEO fixes (canonical/og:url, hreflang, sitemap,
  JSON-LD normalization) are the *sole* intentional differences.

## Risks

- JSON-LD formatting match (mitigation: semantic comparison fallback).
- Word-span headings: `html`-form values must preserve `<span>` structure or
  `animator.js` degradation.
- Hook not cloned across machines (mitigation: installer in flake shellHook).