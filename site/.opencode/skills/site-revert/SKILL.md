---
name: Site Revert
description: Use when the user explicitly asks to roll the live Mandarin Assistant marketing site back to an earlier deploy — "revert the site", "roll back the website", "go back to the deploy from Tuesday", "redeploy the previous version". Lists the last 10 successful GitHub Pages deploys, asks which one, then re-runs that workflow run to redeploy it. Never invoke without an explicit request from the user.
---

# Site revert (roll back the live site)

A revert re-runs an earlier successful "Deploy static content to Pages" run.
GitHub re-runs use the original run's commit SHA, so the old site content goes
live again without changing the branch, the working tree, or any files.

## What this does and does not do

- **Does:** redeploy the exact site built from an earlier commit.
- **Does not:** revert source. The branch still contains the newer content, so
  the next push to `v5-multi-lingual` redeploys it. Say this out loud.
- **Does not:** touch local files or git state. Never commit, push, or
  force-push as part of a revert.

## Preconditions

- The user explicitly asked to revert **in their current message**.
- `gh auth status` is green (the `workflow` scope is required to re-run).
- The chosen run is a **successful** run of `static.yml` created within the
  last **30 days** (GitHub's re-run window; max 50 re-runs per run). Older
  runs cannot be re-run — offer a source revert instead and stop.

## Workflow (from the repo root)

1. **List candidates** — the last 10 successful deploys, newest first. The
   newest success is what is live now (failed deploys never switch Pages):

   ```sh
   gh run list --workflow=static.yml --limit 50 \
     --json databaseId,displayTitle,headSha,createdAt,conclusion \
     --jq '[.[] | select(.conclusion=="success")][:10]
           | to_entries[]
           | "\(.key + 1). \(.value.createdAt)  \(.value.headSha[0:8])  \(.value.databaseId)  \(.value.displayTitle)"'
   ```

   Present it as a numbered table (deployed at, short SHA, title) and mark
   `#1` as **currently live**. Exclude failed runs. Every push to the branch
   deploys the site, so app-only commits appear too — they usually redeploy
   identical content, which is fine.

2. **Ask which one.** Accept a number, a run ID, a short SHA, or a
   date/commit-title description ("the one before the i18n rename"). If the
   choice is ambiguous, ask again — never guess. If the live site is broken,
   the newest success may be the broken deploy; help them pick the one before
   it. Choosing `#1` is a no-op refresh; confirm that is really what they
   want.

3. **Restate and confirm.** Say exactly what will happen: "Redeploy
   `<sha>` — `<title>` from `<date>`? This changes the live site." Require an
   explicit yes before continuing.

4. **Record the current attempt, then re-run all jobs:**

   ```sh
   gh run view <run-id> --json attempt --jq .attempt
   gh run rerun <run-id>
   ```

   Always re-run the whole run. Do **not** use `--failed` (nothing failed) or
   `--job` to re-run only `deploy`: the Pages artifact expires, so the build
   must run again. Do not use `gh workflow run` (it cannot dispatch an
   arbitrary old SHA).

5. **Wait for the new attempt:**

   ```sh
   # poll until the re-run starts (bounded to ~2 minutes), then follow it
   for _ in $(seq 1 24); do
     [ "$(gh run view <run-id> --json attempt --jq .attempt)" -gt "<old-attempt>" ] && break
     sleep 5
   done
   gh run watch <run-id> --exit-status
   ```

   Then confirm the re-run produced a new attempt and succeeded:

   ```sh
   gh run view <run-id> --json attempt,status,conclusion,url
   ```

   `attempt` must be greater than the recorded value, and `conclusion` must be
   `success`. If the build fails, nothing was deployed — the live site is
   unchanged; report the failure and stop.

6. **Verify the live site** (retry briefly; the Pages CDN can lag):

   ```sh
   curl -sS -o /dev/null -w '%{http_code}\n' https://mandarinassistant.com/
   curl -sS -o /dev/null -w '%{http_code}\n' https://mandarinassistant.com/fr/
   ```

   Report both URLs plus the run URL.

7. **Warn about durability.** Repeat that this is a hotfix: the branch still
   has the newer content and the next push to `v5-multi-lingual` will
   overwrite the rollback. If the user wants it to stick, that is a separate
   source revert (restore `site/` from the old commit, commit, and publish via
   the `site-publish` skill) — do not do it unasked.

## Failure modes

- **Run older than 30 days:** cannot re-run. Stop and offer a source revert.
- **A deploy is already running:** the `pages` concurrency group queues the
  re-run behind it; the revert still wins once it runs. But any push after
  the revert queues later and overwrites it — warn the user.
- **Re-run build fails:** nothing deploys; the live site is untouched. Fix or
  choose another run.
- **CDN serves stale content after 200s:** wait and re-check; Pages
  invalidates asynchronously.
