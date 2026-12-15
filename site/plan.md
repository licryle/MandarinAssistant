# Site i18n generation — plan

**Status: COMPLETE** — Steps 1–8 and simplification steps S1–S4 are all
committed on `v5-multi-lingual`. The pipeline is the single source of truth;
nothing left to do except push when ready.

Baby steps: each step is **one commit**, is the smallest increment that makes
sense on its own, and leaves deployment green. Commit style follows the repo
convention: `Website: …`. Design reference: `site/design.md`.

## Step 1 — Docs (this pair of files)

- Commit `site/design.md` + `site/plan.md`.
- Verify: nothing else changes; deploy untouched.

## Step 2 — Runtime: Python in the dev shell

- `flake.nix`: add `python3` + `python3Packages.pyyaml` to the existing devShell
  packages (root flake, so the pre-commit hook can use it from any directory).
- Verify: `nix develop -c python3 -c "import yaml"` succeeds; Gradle/maestro
  shell still works.

## Step 3 — Pipeline scaffold, byte-identical reproduction

- Add `site/template.html` (current DOM + markers/slots), `site/paths.yaml`,
  `site/content/i18n.yaml` (EN + FR content extracted from both pages,
  diff-assisted but manually curated), `site/scripts/generate.py`,
  `site/scripts/check.py`.
- `.gitignore`: add `site/public/`.
- Generator copies assets from their current location (site root) for now.
- **Acceptance (the important bit):** `generate.py` output must be
  byte-identical to the currently committed `site/index.html` and
  `site/fr/index.html` (fallback: semantic JSON-LD equivalence + reviewed diff).
  No SEO changes yet — pure reproduction proves extraction fidelity.
- Verify: `check.py` passes; `git status` shows only new files; old pages
  untouched; deploy unchanged (workflow still uploads `./site`).

## Step 4 — SEO generation (the first intentional diffs)

- Generator emits: per-route `canonical`/`og:url` (fixes FR pointing at root),
  `hreflang` alternates on both pages, `sitemap.xml` including `/fr/`, and
  normalized JSON-LD (fixes the "factionality" typo and `availableLanguages`
  ordering; FAQ built from the same keys as the HTML).
- Verify: diff of regenerated pages vs current ones contains **exactly** these
  fixes and nothing else; `check.py` SEO rules pass; local preview
  (`python3 -m http.server` in `public/`) looks unchanged.

## Step 5 — Deploy switch

- `.github/workflows/static.yml`: setup Python → `pip install pyyaml` → run
  `generate.py` → run `check.py` → upload `./site/public`.
- `git rm` the hand-written `site/index.html`, `site/fr/index.html`,
  `site/sitemap.xml` (they are generated now).
- Verify: workflow reviewed end-to-end; `public/` served locally matches the
  removed pages modulo the Step 4 fixes.

## Step 6 — Assets restructure

- `git mv` `css/ js/ images/ audio/ fonts/ download.html robots.txt llms.txt`
  → `site/assets/`; update `generate.py` copy source. Pure rename, no content
  change; URLs stay absolute (`/css/…`, `/images/…`) so nothing else moves.
- Verify: regenerate → byte-identical to Step 4/5 output; deploy unchanged.

## Step 7 — Pre-commit hook

- `site/scripts/install-hooks.sh` (idempotent) + call from flake `shellHook`;
  hook runs `check.py` (source validation + dry-run + staleness vs `public/`).
- Verify: edit a content key without regenerating → commit is blocked with a
  clear message; regenerate → commit passes; hook survives re-entering the
  dev shell without duplication.

## Step 8 — Cleanup & final pass

- Remove any extraction helper scripts left over from Step 3.
- Full cycle rehearsal: edit one heading in `i18n.yaml` → `generate.py` →
  preview → `check.py` → hook blocks stale commit → regenerate → commit.
- Final review of `public/` output (markers stripped, no sources published).

## Simplification — pure `{{tag}}` template (steps S1–S4)

The `data-i18n` design forces two substitution engines (innerHTML vs
attribute dicts) plus shape heuristics, purely so the template stays valid
HTML. The template is never served — only `public/` is — so markers buy
nothing. Replace them with plain `{{tag}}` placeholders everywhere, and
flatten the YAML so every translatable leaf is exactly `en:`/`fr:` strings.

Decisions (agreed):

- Groups stay for readability; every leaf is strictly `en:`/`fr:` strings.
  No attribute-level dicts — attribute names live in the template.
- `ma_widgets` becomes structured YAML (word → `en:`/`fr:`); the generator
  emits the JSON with `json.dumps`. Only diff: whitespace inside the
  `<script id="ma-widgets">` blob (animator.js does `JSON.parse`, so
  formatting is irrelevant).
- Locale switcher: 4 plain YAML keys (`locale_switch.en_href`,
  `locale_switch.en_class`, `locale_switch.fr_href`, `locale_switch.fr_class`);
  zero generator logic.
- Head slots unify into the same namespace: `{{meta.title}}` etc.
  `{{canonical}}`, `{{og_url}}`, `{{hreflang_links}}`, `{{jsonld}}` remain
  generator-provided (derived from `paths.yaml` / the JSON-LD builder).
- Tests: pytest under `site/tests/`, run by the pre-commit hook.

### Step S1 — Pure-tag pipeline (one commit)

- Convert `template.html`: every marker → `{{tag}}` (attributes inline,
  ma_widgets as one tag); rename the 10 head slots to `{{meta.*}}`.
- Flatten `i18n.yaml`: drop the attribute level from the 9 attr-mode keys,
  restructure `ma_widgets` into word pairs, replace the two
  `classlocaleswitch__*` keys with the `locale_switch` group.
- `generate.py`: single substitution engine + widget-JSON builder; drop
  marker walking, shape detection, and the strip pass.
- `check.py`: orphan/parity/presence become tag↔key set operations;
  remove the dead reference comparison (hand-written pages are gone).
- Acceptance: `check.py` passes; regenerated output byte-identical to the
  previous `public/` **except** the ma_widgets script-blob whitespace.

### Step S2 — Checker upgrades (one commit)

- Valid-HTML validation of generated pages (stdlib `HTMLParser` tag balance,
  void elements + self-closed SVG handled).
- Orphan-CSS detection both directions (CSS ↔ HTML/JS) as non-blocking
  WARN with an ignore list (`framer-*` utilities are legitimately dynamic).

### Step S3 — Tests (one commit)

- `pytest` in the devShell (`flake.nix`); `site/tests/` suite: unit tests
  for the substitution engine, widget builder, and checker functions;
  integration test rendering the real site into memory.
- Pre-commit hook: run `check.py` then pytest when `site/` is staged.

### Step S4 — Docs & final pass (one commit)

- `design.md` updated to the pure-tag design; plan marked complete.
- Full rehearsal: edit a key → generate → pytest → check → preview →
  hook blocks stale → regenerate → commit.

## Notes

- Work happens on `v5-multi-lingual` (the deploy branch); pushes trigger the
  Pages workflow, so Steps 4–5 should be verified locally before pushing.
- Rollback: every step is additive or a rename except Step 5 (deletes the
  hand-written pages) — revert that single commit to restore the old deploy.