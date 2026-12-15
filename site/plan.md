# Site i18n generation — plan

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

## Notes

- Work happens on `v5-multi-lingual` (the deploy branch); pushes trigger the
  Pages workflow, so Steps 4–5 should be verified locally before pushing.
- Rollback: every step is additive or a rename except Step 5 (deletes the
  hand-written pages) — revert that single commit to restore the old deploy.