#!/usr/bin/env python3
"""Validate the site generation pipeline. See site/design.md ("check.py").

Checks 1-6: orphans both directions, parity, dry-run/idempotency/staleness,
presence, asset resolution, SEO (canonical/og:url/hreflang/sitemap/JSON-LD).

While the hand-written reference pages still exist (Step 3-4), the generated
output is compared against them: only the approved content fixes and SEO
normalizations may differ. Once the references are removed (Step 5) that
section skips itself.

Usage: python3 site/scripts/check.py
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402

SITE = generate.SITE
PROBLEMS = []


def fail(msg):
    PROBLEMS.append(msg)


def resolve(data, key):
    node = data
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def is_leaf(node):
    return generate.entry_shape(node) is not None


generate_STRUCTURED = {"meta", "features", "app_languages", "app_description"}


def collect_leaves(data, markers):
    """Walk the content tree and classify dotted paths as used (leaf,
    referenced by a marker) or orphan (leaf, not referenced). A shaped node
    whose children carry the markers (e.g. `faq`) is a group: descend."""
    used, orphans = [], []

    def walk(prefix, node):
        if is_leaf(node):
            if prefix in markers:
                used.append(prefix)
            elif isinstance(node, dict) \
                    and any(f"{prefix}.{k}" in markers for k in node):
                for k, v in node.items():
                    walk(f"{prefix}.{k}", v)
            else:
                orphans.append(prefix)
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else k, v)

    for top, node in data.items():
        if top in generate_STRUCTURED:
            continue
        walk(top, node)
    return used, orphans


def check_orphans(markers, data):
    # Direction 1: every template marker resolves to a content leaf.
    for key in sorted(markers):
        node = resolve(data, key)
        if node is None or not is_leaf(node):
            fail(f"orphan marker: template key {key!r} does not resolve "
                 f"to a content leaf in i18n.yaml")
    # Direction 2: every content leaf is referenced by a marker
    # (structured keys feed slots/JSON-LD instead, so they are exempt).
    _, orphans = collect_leaves(data, markers)
    for leaf in sorted(orphans):
        fail(f"orphan content: i18n.yaml key {leaf!r} is not used by "
             f"any template marker")


def check_nonempty(prefix, node):
    if generate.entry_shape(node) == "attr":
        # {attr_name: {en, fr}} — values nested under the attribute name.
        for attr, pair in node.items():
            for loc in ("en", "fr"):
                v = pair.get(loc)
                if not isinstance(v, str) or not v:
                    fail(f"parity: {prefix!r} attribute {attr!r} has a "
                         f"missing/empty {loc} value")
        return
    for loc in ("en", "fr"):
        v = node.get(loc)
        if not isinstance(v, str) or not v:
            fail(f"parity: {prefix!r} missing/empty {loc} value")


def check_parity(data, slots, markers):
    # Route-derived slots come from paths.yaml, not from content.
    missing = generate.PATH_SLOTS - slots
    if missing:
        fail(f"parity: template missing route-derived slots: "
             f"{sorted(missing)}")
    # meta feeds the head slots: 1:1 mapping, no leftovers either side.
    meta_keys = set(data.get("meta", {}))
    content_slots = slots - generate.PATH_SLOTS
    if content_slots - meta_keys:
        fail(f"parity: slots without meta keys: "
             f"{sorted(content_slots - meta_keys)}")
    if meta_keys - content_slots:
        fail(f"parity: meta keys without slots: "
             f"{sorted(meta_keys - content_slots)}")
    for k, v in data.get("meta", {}).items():
        check_nonempty(f"meta.{k}", v)

    # features: list of {en, fr}; app_languages: per-locale lists.
    feats = data.get("features", [])
    if not isinstance(feats, list) or not feats:
        fail("parity: features missing/empty")
    else:
        for i, item in enumerate(feats):
            check_nonempty(f"features[{i}]", item)
    langs = data.get("app_languages", {})
    en_l, fr_l = langs.get("en"), langs.get("fr")
    if not isinstance(en_l, list) or not en_l:
        fail("parity: app_languages.en missing/empty")
    if not isinstance(fr_l, list) or not fr_l:
        fail("parity: app_languages.fr missing/empty")
    if isinstance(en_l, list) and isinstance(fr_l, list) \
            and len(en_l) != len(fr_l):
        fail(f"parity: app_languages length mismatch: "
             f"en={len(en_l)} fr={len(fr_l)}")
    check_nonempty("app_description", data.get("app_description", {}))

    # All marker-targeted leaves: both locales non-empty.
    used, _ = collect_leaves(data, markers)
    for leaf in used:
        check_nonempty(leaf, resolve(data, leaf))


def find_node(obj, key):
    """First dict node (depth-first) containing `key`."""
    if isinstance(obj, dict):
        if key in obj:
            return obj
        for v in obj.values():
            r = find_node(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_node(v, key)
            if r is not None:
                return r
    return None


def jsonld_of(html):
    m = re.search(r'<script type="application/ld\+json" id="seo-jsonld">'
                  r"(.*?)</script>", html, re.S)
    if not m:
        return None, html
    try:
        return json.loads(m.group(1)), html[:m.start()] + html[m.end():]
    except json.JSONDecodeError as e:
        fail(f"seo: JSON-LD block is not valid JSON: {e}")
        return None, html


def diff_paths(a, b, path="$", out=None):
    if out is None:
        out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}")
            else:
                diff_paths(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path} (length)")
        for i, (x, y) in enumerate(zip(a, b)):
            diff_paths(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append(path)
    return out


# Approved diffs against the hand-written reference pages, per locale.
# Step 3 content fixes + Step 4 JSON-LD normalizations.
APPROVED_JSONLD = {
    "en": [
        "$.@graph[3].mainEntity[2].acceptedAnswer.text",  # FAQ a3 wording
        "$.@graph[3].mainEntity[5].acceptedAnswer.text",  # FAQ a6 'aroad'
        "$.@graph[3].mainEntity[6].acceptedAnswer.text",  # FAQ a7 'aroad'
        "$.@graph[1].contactPoint.availableLanguage",     # ordering: page lang first
        "$.@graph[2].featureList",                        # 'factionality' typo
    ],
    "fr": [],
}


def covered(path, approved):
    """True if `path` is an approved diff path or nested under one."""
    return any(path == a or path.startswith(a + "[")
               or path.startswith(a + ".") for a in approved)


def check_references(outputs, paths):
    """Compare generated output against the hand-written reference pages
    while they exist (Step 3/4 acceptance; skipped after Step 5). Only the
    approved content fixes and SEO normalizations may differ."""
    domain = paths["domain"]
    want_links = {
        f'    <link rel="alternate" hreflang="{r["hreflang"]}" '
        f'href="{domain + r["path"]}">'
        for r in paths["routes"]
    }
    hreflang_re = re.compile(r'^    <link rel="alternate" hreflang="[^"]*" '
                             r'href="[^"]*">$')
    for route in paths["routes"]:
        locale = route["locale"]
        ref_path = SITE / route["out"]
        if not ref_path.exists():
            continue
        own = domain + route["path"]
        gen_ld, gen_rest = jsonld_of(outputs[locale])
        ref_ld, ref_rest = jsonld_of(ref_path.read_text(encoding="utf-8"))
        if gen_ld is None or ref_ld is None:
            fail(f"reference: JSON-LD block not found for {locale}")
            continue
        # JSON-LD: only approved fields may differ.
        bad = [p for p in diff_paths(gen_ld, ref_ld)
               if not covered(p, APPROVED_JSONLD[locale])]
        if bad:
            fail(f"reference: {locale} JSON-LD differs beyond approved "
                 f"fixes: {bad}")
        # Body: the hreflang alternates are new (Step 4) and identical on
        # every page; strip them, then the rest must match line-for-line
        # except approved fixes.
        gl, rl = gen_rest.split("\n"), ref_rest.split("\n")
        inserted = [l for l in gl if hreflang_re.match(l)]
        if set(inserted) != want_links or len(inserted) != len(want_links):
            fail(f"reference: {locale} hreflang lines are not exactly the "
                 f"expected alternates: {sorted(inserted)}")
            continue
        gl = [l for l in gl if not hreflang_re.match(l)]
        if len(gl) != len(rl):
            fail(f"reference: {locale} body line count differs "
                 f"({len(gl)} vs {len(rl)})")
            continue
        for i, (g, r) in enumerate(zip(gl, rl), start=1):
            if g == r:
                continue
            if r.startswith('    <link rel="canonical" href="') \
                    and g == f'    <link rel="canonical" href="{own}">':
                continue  # Step 4: canonical now points at the route itself
            if r.startswith('    <meta property="og:url" content="') \
                    and g == f'    <meta property="og:url" content="{own}">':
                continue  # Step 4: og:url likewise
            if r.replace("data-framer-badle", "data-framer-bundle") == g:
                continue  # Step 3: bundle typo fix (EN)
            if "aroad" in r and r.replace("aroad", "around") == g:
                continue  # Step 3: FAQ a7 typo fix (EN)
            fail(f"reference: {locale} body line {i} differs beyond "
                 f"approved fixes:\n  generated: {g[:120]}\n"
                 f"  reference: {r[:120]}")


def check_presence(outputs, data, markers):
    for locale, html in outputs.items():
        if "data-i18n=" in html:
            fail(f"presence: marker attribute leaked into {locale} output")
        if re.search(r"\{\{\w+\}\}", html):
            fail(f"presence: unfilled slot in {locale} output")
        for key in sorted(markers):
            node = resolve(data, key)
            values = ([node[locale]] if generate.entry_shape(node) == "html"
                      else [p[locale] for p in node.values()])
            for v in values:
                if v not in html:
                    fail(f"presence: value of key {key!r} ({locale}) not "
                         f"found in output")
        for k, v in data["meta"].items():
            if v[locale] not in html:
                fail(f"presence: meta.{k} ({locale}) not found in output")
        # JSON-LD carries FAQ/features/app fields: verify the locale values
        # are present field-by-field (FAQ answers collapsed to one line).
        ld, _ = jsonld_of(html)
        faq_node = find_node(ld, "mainEntity")
        sa_node = find_node(ld, "featureList")
        if faq_node is None or sa_node is None:
            fail(f"presence: JSON-LD FAQPage/SoftwareApplication node not "
                 f"found in {locale} output")
            continue
        for i, entity in enumerate(faq_node["mainEntity"], start=1):
            q = data["faq"][f"q{i}"][locale]
            a = generate.collapse_ws(data["faq"][f"a{i}"][locale])
            if entity["name"] != q:
                fail(f"presence: JSON-LD FAQ q{i} ({locale}) mismatch")
            if entity["acceptedAnswer"]["text"] != a:
                fail(f"presence: JSON-LD FAQ a{i} ({locale}) mismatch")
        if sa_node["description"] != data["app_description"][locale]:
            fail(f"presence: JSON-LD app_description ({locale}) mismatch")
        if sa_node["featureList"] != [f[locale] for f in data["features"]]:
            fail(f"presence: JSON-LD featureList ({locale}) mismatch")
        if sa_node["inLanguage"] != data["app_languages"][locale]:
            fail(f"presence: JSON-LD inLanguage ({locale}) mismatch")


def check_seo(outputs, paths, sitemap):
    """Check 6 (design.md): canonical/og:url equal domain + own path,
    hreflang covers all routes, sitemap covers all routes. JSON-LD parse
    validity is enforced by jsonld_of()."""
    domain = paths["domain"]
    for route in paths["routes"]:
        locale = route["locale"]
        own = domain + route["path"]
        html = outputs[locale]
        m = re.search(r'<link rel="canonical" href="([^"]*)"', html)
        if not m or m.group(1) != own:
            fail(f"seo: {locale} canonical is "
                 f"{m.group(1) if m else None!r}, expected {own!r}")
        m = re.search(r'<meta property="og:url" content="([^"]*)"', html)
        if not m or m.group(1) != own:
            fail(f"seo: {locale} og:url is "
                 f"{m.group(1) if m else None!r}, expected {own!r}")
        got = dict(re.findall(
            r'<link rel="alternate" hreflang="([^"]*)" href="([^"]*)"', html))
        want = {r["hreflang"]: domain + r["path"] for r in paths["routes"]}
        if got != want:
            fail(f"seo: {locale} hreflang alternates {got} != {want}")
        if f"<loc>{own}</loc>" not in sitemap:
            fail(f"seo: sitemap is missing <loc>{own}</loc>")


def check_assets(outputs):
    # Absolute refs are public-root-relative; when public/ does not exist
    # yet (fresh clone), verify them under site/assets/ instead.
    base = (generate.PUBLIC_DIR if generate.PUBLIC_DIR.exists()
            else generate.ASSETS_DIR)
    routes = {r["path"] for r in generate.load_paths()["routes"]}
    seen = set()
    for html in outputs.values():
        for ref in re.findall(r'(?:src|href)="([^"]+)"', html):
            if not ref.startswith("/") or ref.startswith("//"):
                continue
            if ref in seen:
                continue
            seen.add(ref)
            if ref in routes:
                continue
            target = ref.lstrip("/") or "index.html"
            if not (base / target).exists():
                fail(f"assets: {ref!r} does not resolve under {base.name}/")


def main():
    data = generate.load_content()
    paths = generate.load_paths()
    template = generate.TEMPLATE_PATH.read_text(encoding="utf-8")
    markers = set(re.findall(r'data-i18n="([^"]+)"', template))
    slots = set(re.findall(r"\{\{(\w+)\}\}", template)) - {"jsonld"}

    check_orphans(markers, data)
    check_parity(data, slots, markers)

    # Dry-run: render each locale twice into memory (idempotent), then
    # compare against public/ if it exists (staleness) and against the
    # reference pages while they exist.
    outputs = {}
    for route in paths["routes"]:
        a = generate.render(route["locale"], data, template, paths, route)
        b = generate.render(route["locale"], data, template, paths, route)
        if a != b:
            fail(f"dry-run: {route['locale']} render is not idempotent")
        outputs[route["locale"]] = a
        stale = generate.PUBLIC_DIR / route["out"]
        if stale.exists() and stale.read_text(encoding="utf-8") != a:
            fail(f"stale: public/{route['out']} does not match generated "
                 f"output (run generate.py)")

    sitemap = generate.sitemap_xml(paths)
    if generate.sitemap_xml(paths) != sitemap:
        fail("dry-run: sitemap generation is not idempotent")
    stale_sm = generate.PUBLIC_DIR / "sitemap.xml"
    if stale_sm.exists() and stale_sm.read_text(encoding="utf-8") != sitemap:
        fail("stale: public/sitemap.xml does not match generated output "
             "(run generate.py)")

    check_references(outputs, paths)
    check_presence(outputs, data, markers)
    check_seo(outputs, paths, sitemap)
    check_assets(outputs)

    if PROBLEMS:
        print(f"check.py: {len(PROBLEMS)} problem(s):", file=sys.stderr)
        for p in PROBLEMS:
            print(f"  - {p}", file=sys.stderr)
        sys.exit(1)
    print("check.py: all checks passed")


if __name__ == "__main__":
    main()
