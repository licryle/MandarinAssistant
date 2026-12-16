---
name: Site Preview
description: Use when the user wants to see the Mandarin Assistant marketing site locally before publishing — "preview it", "let me see it", "show me how it looks", "check it in a browser". Regenerates site/public/ and serves it on localhost.
---

# Site preview

`site/public/` is a generated build artifact: always regenerate before serving,
and never edit it by hand.

## Workflow (from the repo root)

1. **Regenerate:**

   ```sh
   nix develop -c python3 site/scripts/generate.py
   ```

2. **Green lights are required** — a preview of broken output helps nobody:

   ```sh
   nix develop -c python3 site/scripts/check.py
   nix develop -c python3 -m pytest site/tests -q
   ```

3. **Serve** in the background:

   ```sh
   nix develop -c python3 -m http.server 8000 --directory site/public
   ```

   If port 8000 is busy, use 8080 or 3000 and tell the user which port you used.

4. **Give the URLs:**
   - English: `http://localhost:8000/`
   - French: `http://localhost:8000/fr/`

5. **Caveats worth mentioning:**
   - Internal links and assets are root-relative, so everything works locally.
   - The absolute `https://mandarinassistant.com/download.html` "Download"
     buttons leave the preview and open the live site.
   - `canonical` / `og:url` / `hreflang` / `sitemap.xml` point at the
     production domain — harmless for local browsing.

6. After any content or design edit, rerun step 1 before the user refreshes.
   Stop the server when the user is done or asks.