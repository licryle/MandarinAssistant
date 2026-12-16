#!/usr/bin/env python3
"""Validate the site generation pipeline. See site/design.md ("check.py").

Blocking checks: orphans both directions ({{tag}} <-> i18n.yaml leaves),
parity, dry-run/idempotency/staleness, presence, asset resolution,
SEO (canonical/og:url/hreflang/sitemap/JSON-LD), HTML tag balance.
Non-blocking: orphan-CSS report (warn only, with ignore lists).

Usage: python3 site/scripts/check.py
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402

PROBLEMS = []
WARNINGS = []

# YAML keys consumed by the generator (JSON-LD / ma_widgets blob) that have
# no template tags of their own: exempt from the orphan check, validated
# separately instead (parity + presence). app_description now has its own
# {{app_description}} tag in the JSON-LD, so it is a normal content leaf.
GENERATOR_KEYS = {"feature_list", "app_languages", "ma_widgets"}

# HTML5 void elements (no closing tag); also covers self-closed SVG shapes.
VOID_ELEMENTS = frozenset([
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
])

# CSS classes applied at runtime (Framer runtime state classes and
# framer-* utilities) that never appear in static markup.
CSS_RUNTIME_IGNORE = {
    "direction-both", "direction-horizontal", "direction-vertical",
    "isCurrent", "no-device", "rich-text-wrapper", "scrollbar-hidden",
    "text-styles-preset-reset",
}
CSS_RUNTIME_IGNORE_PREFIXES = ("framer-",)

# Classes in markup with no CSS rule of their own: state markers styled via
# sibling selectors, and semantic/BEM hooks that carry no styling.
HTML_UNSTYLED_IGNORE = {
    "analyse__phone-frame--highlight", "analyse__widget", "is-closed",
    "preparer__image", "showcase__widget",
}


def fail(msg):
    PROBLEMS.append(msg)


def warn(msg):
    WARNINGS.append(msg)


def resolve(data, key):
    node = data
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def collect_leaves(data, locales):
    """Dotted paths of every taggable {<locale>: str} leaf, keyed by the
    route locales. Groups (meta, faq, nav, ...) are descended into;
    generator-only keys are skipped."""
    leaves = []

    def walk(prefix, node):
        if generate.is_leaf(node, locales):
            leaves.append(prefix)
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else k, v)

    for top, node in data.items():
        if top in GENERATOR_KEYS:
            continue
        walk(top, node)
    return leaves


def check_orphans(tags, data, locales):
    leaves = set(collect_leaves(data, locales))
    # Direction 1: every content tag resolves to a leaf. Tags may point
    # directly into a generator group (e.g. {{ma_widgets.ni-hao}}): those
    # are outside the leaf set by design, so they pass by resolving instead.
    for key in sorted(tags - generate.GENERATOR_SLOTS):
        if key in leaves:
            continue
        if key.split(".", 1)[0] in GENERATOR_KEYS \
                and generate.is_leaf(resolve(data, key), locales):
            continue
        fail(f"orphan tag: template {{{{{key}}}}} does not resolve to a "
             f"content leaf in i18n.yaml")
    # Direction 2: every leaf is referenced by a tag.
    for leaf in sorted(leaves - tags):
        fail(f"orphan content: i18n.yaml key {leaf!r} is not used by "
             f"any template tag")


def check_nonempty(prefix, node, locales):
    for loc in locales:
        v = node.get(loc) if isinstance(node, dict) else None
        if not isinstance(v, str) or not v:
            fail(f"parity: {prefix!r} missing/empty {loc} value")


def check_parity(data, tags, locales):
    # Route-derived slots come from paths.yaml, not from content.
    missing = generate.PATH_SLOTS - tags
    if missing:
        fail(f"parity: template missing route-derived slots: "
             f"{sorted(missing)}")
    # feature_list: list of {<locale>: str}; app_languages: per-locale lists.
    feats = data.get("feature_list", [])
    if not isinstance(feats, list) or not feats:
        fail("parity: feature_list missing/empty")
    else:
        for i, item in enumerate(feats):
            check_nonempty(f"feature_list[{i}]", item, locales)
    app_langs = data.get("app_languages", {})
    app_lists = {loc: app_langs.get(loc) for loc in locales}
    for loc, lst in app_lists.items():
        if not isinstance(lst, list) or not lst:
            fail(f"parity: app_languages.{loc} missing/empty")
    lengths = {loc: len(lst) for loc, lst in app_lists.items()
               if isinstance(lst, list)}
    if len(set(lengths.values())) > 1:
        fail(f"parity: app_languages length mismatch: {lengths}")
    check_nonempty("app_description", data.get("app_description", {}), locales)
    # ma_widgets: word pairs feed the JSON blob; every locale non-empty.
    widgets = data.get("ma_widgets", {})
    if not isinstance(widgets, dict) or not widgets:
        fail("parity: ma_widgets missing/empty")
    else:
        for k, pair in widgets.items():
            check_nonempty(f"ma_widgets.{k}", pair, locales)
    # All tag-targeted leaves (meta.*, faq.*, body copy, ...): non-empty.
    for leaf in sorted(set(collect_leaves(data, locales)) & tags):
        check_nonempty(leaf, resolve(data, leaf), locales)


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


def check_presence(outputs, data, tags, locales):
    content_tags = set(collect_leaves(data, locales)) \
        & (tags - generate.GENERATOR_SLOTS)
    for locale, html in outputs.items():
        if generate.TAG_RE.search(html):
            fail(f"presence: unfilled tag in {locale} output")
        for key in sorted(content_tags):
            if resolve(data, key)[locale] not in html:
                fail(f"presence: value of tag {key!r} ({locale}) not "
                     f"found in output")
        # ma_widgets blob: must parse and match the YAML word pairs.
        m = re.search(r'<script type="application/json" id="ma-widgets">'
                      r"(.*?)</script>", html, re.S)
        if m is None:
            fail(f"presence: ma-widgets script not found in {locale} output")
        else:
            try:
                blob = json.loads(m.group(1))
            except json.JSONDecodeError as e:
                fail(f"presence: ma-widgets blob is not valid JSON "
                     f"({locale}): {e}")
            else:
                want = {"words": {k: p[locale]
                                  for k, p in data["ma_widgets"].items()}}
                if blob != want:
                    fail(f"presence: ma-widgets blob ({locale}) does not "
                         f"match i18n.yaml word pairs")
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
        if sa_node["featureList"] != [f[locale] for f in data["feature_list"]]:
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


class TagBalanceParser(HTMLParser):
    """Track open tags to verify generated HTML is well-nested.

    Void elements and self-closed tags (<path .../>) are skipped; on a
    mismatch the parser recovers by popping to the matching open tag so one
    error does not cascade.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID_ELEMENTS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass  # <br/> or self-closed SVG shape: nothing to balance

    def handle_endtag(self, tag):
        if tag in VOID_ELEMENTS:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}>")
        elif self.stack[-1] != tag:
            self.errors.append(f"</{tag}> does not close <{self.stack[-1]}>")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()

    def report(self):
        return self.errors + [f"unclosed <{t}>" for t in self.stack]


def check_valid_html(outputs):
    for locale, html in outputs.items():
        parser = TagBalanceParser()
        parser.feed(html)
        parser.close()
        for err in parser.report():
            fail(f"html: {locale} output has unbalanced tags: {err}")


def css_class_tokens():
    """Class selectors defined in site.css (comments and url() contents
    stripped so data-URI noise like www.w3.org / .woff2 is not matched)."""
    css = generate.ASSETS_DIR.joinpath("css", "site.css").read_text(
        encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"url\([^)]*\)", "url()", css)
    return set(re.findall(r"\.(-?[_a-zA-Z][\w-]*)", css))


def js_class_tokens():
    """Class names animator.js touches: selector strings, classList calls,
    the states/cls arrays, and classes styled by its injected <style> blocks."""
    js = generate.ASSETS_DIR.joinpath("js", "animator.js").read_text(
        encoding="utf-8")
    classes = set()
    for sel in re.findall(r"querySelector(?:All)?\(\s*'([^']*)'", js, re.S):
        classes.update(re.findall(r"\.([-\w]+)", sel))
    for m in re.finditer(r"classList\.\w+\(\s*'([^']*)'", js):
        classes.update(m.group(1).split())
    for pattern in (r"states:\s*\[([^\]]*)\]", r"cls:\s*'([^']*)'"):
        for chunk in re.findall(pattern, js):
            for s in re.findall(r"'([^']*)'", chunk):
                classes.update(s.split())
    for s in re.findall(r"textContent = '([^']*)'", js):
        classes.update(re.findall(r"\.(-?[_a-zA-Z][\w-]*)", s))
    return classes


def check_orphan_css(outputs):
    """Non-blocking orphan-CSS report, both directions.

    CSS -> markup: every CSS class should appear in generated HTML or be
    touched by animator.js (ignore list: Framer runtime classes).
    Markup -> CSS: every class in markup should have a rule or be on the
    ignore list (state markers, semantic hooks).
    """
    css_classes = css_class_tokens()
    html_classes = set()
    for html in outputs.values():
        for attr in re.findall(r'class="([^"]*)"', html):
            html_classes.update(attr.split())
    used = html_classes | js_class_tokens()

    for cls in sorted(css_classes - used):
        if cls in CSS_RUNTIME_IGNORE or cls.startswith(CSS_RUNTIME_IGNORE_PREFIXES):
            continue
        warn(f"orphan-css: {cls!r} is defined in site.css but never used "
             f"in markup or JS")
    for cls in sorted(used - css_classes):
        if cls in HTML_UNSTYLED_IGNORE:
            continue
        warn(f"orphan-css: {cls!r} is used in markup/JS but has no CSS rule")


def main():
    data = generate.load_content()
    paths = generate.load_paths()
    template = generate.TEMPLATE_PATH.read_text(encoding="utf-8")
    tags = set(generate.TAG_RE.findall(template))
    langs = generate.locales(paths)
    if len(set(langs)) != len(langs):
        fail(f"routes: duplicate locales in paths.yaml: {langs}")

    check_orphans(tags, data, langs)
    check_parity(data, tags, langs)

    # Dry-run: render each locale twice into memory (idempotent), then
    # compare against public/ if it exists (staleness).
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
        fail(f"stale: public/sitemap.xml does not match generated output "
             f"(run generate.py)")

    check_presence(outputs, data, tags, langs)
    check_seo(outputs, paths, sitemap)
    check_assets(outputs)
    check_valid_html(outputs)
    check_orphan_css(outputs)

    if PROBLEMS:
        print(f"check.py: {len(PROBLEMS)} problem(s):", file=sys.stderr)
        for p in PROBLEMS:
            print(f"  - {p}", file=sys.stderr)
        sys.exit(1)
    if WARNINGS:
        print(f"check.py: {len(WARNINGS)} warning(s) (non-blocking):")
        for w in WARNINGS:
            print(f"  - {w}")
    print("check.py: all checks passed")


if __name__ == "__main__":
    main()