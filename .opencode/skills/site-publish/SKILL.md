---
name: Site Publish
description: Use when the user explicitly asks to publish, deploy, release, or push the Mandarin Assistant marketing site to production (mandarinassistant.com). Pushing to v5-multi-lingual triggers the GitHub Pages deploy workflow. Never invoke without an explicit request from the user.
---

# Site publish (production)

Pushing to `v5-multi-lingual` triggers the "Deploy static content to Pages"
GitHub workflow, which regenerates, checks, tests, and deploys `site/public/`
to https://mandarinassistant.com. This is the only sanctioned path to
production.

## Preconditions

- The user has explicitly asked to publish **in their current message** — never
  push proactively, and never push work-in-progress during development.
- All gates green locally (from the repo root):

  ```sh
  nix develop -c python3 site/scripts/generate.py
  nix develop -c python3 site/scripts/check.py
  nix develop -c python3 -m pytest site/tests -q
  ```

- If recent changes have not been reviewed, offer the `site-preview` skill first.

## Workflow (from the repo root)

1. `git status --short --branch` — confirm you are on `v5-multi-lingual` (the
   only branch that triggers the Pages deploy) and review exactly what will ship.
2. Stage the source changes (e.g. `git add site/`). `site/public/` is
   gitignored — never `git add -f` it.
3. Commit from the dev shell so the pre-commit hook can run check.py + pytest:

   ```sh
   nix develop -c git commit -m "site: <what changed>"
   ```

   If the hook fails, fix the underlying problem — never `--no-verify`.
4. Push: `git push origin v5-multi-lingual`. Never force-push.
5. Watch the deploy: `gh run watch` (or `gh run list --limit 3`) for
   "Deploy static content to Pages".
6. Report the live URLs — https://mandarinassistant.com/ and
   https://mandarinassistant.com/fr/ — once the workflow succeeds. If CI fails,
   reproduce locally with the same commands and fix forward.