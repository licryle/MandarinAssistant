#!/usr/bin/env python3
"""Validate the site generation pipeline. See site/design.md ("check.py").

Blocking checks: orphans both directions ({{tag}} <-> i18n.yaml leaves),
parity, dry-run/idempotency/staleness, presence, asset resolution,
SEO (canonical/og:url/hreflang/sitemap/JSON-LD), HTML tag balance.
Non-blocking: orphan-CSS report (warn only), driven entirely by the
css_report section of site/check.yaml — skipped when that file is absent.

Usage: python3 site/scripts/check.py
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402

PROBLEMS = []
WARNINGS = []

# Optional site-specific checker config (design.md "check.py").
CHECK_CONFIG_PATH = generate.SITE / "check.yaml"


def load_css_report_config():
    """The css_report section of site/check.yaml, or None when absent (the
    orphan-CSS report is then skipped). Returns None also when the file
    exists but defines no css_report section."""
    if not CHECK_CONFIG_PATH.exists():
        return None
    config = yaml.safe_load(CHECK_CONFIG_PATH.read_text(encoding="utf-8"))
    return config.get("css_report") if config else None


# JSON script blocks (application/json, application/ld+json) are parsed for
# validity; content leaves are checked for presence in the HTML output.

# HTML5 void elements (no closing tag); also covers self-closed SVG shapes.
VOID_ELEMENTS = frozenset([
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
])


def fail(msg):
    PROBLEMS.append(msg)


def warn(msg):
    WARNINGS.append(msg)


def resolve(data, key):
    """Dotted-path lookup into a tree of dicts and lists (numeric segments
    index lists, e.g. feature_list.0)."""
    node = data
    for part in key.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() \
                and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def collect_leaves(data, locales):
    """Dotted paths of every taggable {<locale>: str} leaf, keyed by the
    route locales. Groups (dicts) and lists are descended into; list
    elements use numeric path segments."""
    leaves = []

    def walk(prefix, node):
        if generate.is_leaf(node, locales):
            leaves.append(prefix)
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else k, v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(f"{prefix}.{i}", v)

    for top, node in data.items():
        walk(top, node)
    return leaves


def check_orphans(tags, data, locales, paths):
    leaves = set(collect_leaves(data, locales))
    # Direction 1: every template tag is a content leaf, or a path-context
    # tag ({{paths.*}}, {{routes.N.*}}, {{route.*}}, {{locales.N}})
    # resolving to a scalar for every route.
    for key in sorted(tags):
        if key in leaves:
            continue
        if key.split(".", 1)[0] in generate.CONTEXT_KEYS:
            for route in paths["routes"]:
                try:
                    value = generate.tag_value(key, data, paths, route,
                                               route["locale"])
                except (KeyError, ValueError) as e:
                    fail(f"orphan tag: path-context tag {{{{{key}}}}} "
                         f"does not resolve for route {route['path']}: {e}")
                    break
                if not isinstance(value, str):
                    fail(f"orphan tag: path-context tag {{{{{key}}}}} is "
                         f"not a scalar value")
                    break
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


def check_parity(data, locales):
    """Every node is either a route-locale leaf with non-empty values in
    every locale, or a group (dict/list) of them. Forgetting a locale on
    any leaf is caught as a malformed node."""
    def walk(prefix, node):
        if generate.is_leaf(node, locales):
            check_nonempty(prefix, node, locales)
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else k, v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(f"{prefix}.{i}", v)
        else:
            fail(f"parity: {prefix!r} is not a route-locale leaf or group")

    for top, node in data.items():
        walk(top, node)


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


def check_presence(outputs, data, locales):
    """Every leaf value appears in every locale's output, no unfilled tags
    survive, and every JSON script block parses."""
    leaves = collect_leaves(data, locales)
    for locale, html in outputs.items():
        if generate.TAG_RE.search(html):
            fail(f"presence: unfilled tag in {locale} output")
        for key in leaves:
            if resolve(data, key)[locale] not in html:
                fail(f"presence: value of tag {key!r} ({locale}) not "
                     f"found in output")
        for m in re.finditer(
                r'<script type="application/(?:ld\+)?json"[^>]*>'
                r"(.*?)</script>", html, re.S):
            try:
                json.loads(m.group(1))
            except json.JSONDecodeError as e:
                fail(f"presence: JSON script block is not valid JSON "
                     f"({locale}): {e}")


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


def css_class_tokens(css_path):
    """Class selectors defined in a CSS file (comments and url() contents
    stripped so data-URI noise like www.w3.org / .woff2 is not matched)."""
    css = css_path.read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"url\([^)]*\)", "url()", css)
    return set(re.findall(r"\.(-?[_a-zA-Z][\w-]*)", css))


def js_class_tokens(js_path):
    """Class names a JS file touches: selector strings, classList calls,
    the states/cls arrays, and classes styled by its injected <style> blocks."""
    js = js_path.read_text(encoding="utf-8")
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


def check_orphan_css(outputs, config):
    """Non-blocking orphan-CSS report, both directions, driven entirely by
    the css_report section of site/check.yaml (paths relative to site/).

    CSS -> markup: every CSS class should appear in generated HTML or be
    touched by the JS file (css_runtime_ignore / _prefixes: runtime classes).
    Markup -> CSS: every class in markup should have a rule or be on
    html_unstyled_ignore (state markers, semantic hooks).
    """
    css_classes = css_class_tokens(generate.SITE / config["css"])
    html_classes = set()
    for html in outputs.values():
        for attr in re.findall(r'class="([^"]*)"', html):
            html_classes.update(attr.split())
    used = html_classes | js_class_tokens(generate.SITE / config["js"])

    runtime_ignore = set(config.get("css_runtime_ignore") or ())
    runtime_prefixes = tuple(config.get("css_runtime_ignore_prefixes") or ())
    unstyled_ignore = set(config.get("html_unstyled_ignore") or ())

    for cls in sorted(css_classes - used):
        if cls in runtime_ignore or cls.startswith(runtime_prefixes):
            continue
        warn(f"orphan-css: {cls!r} is defined in {config['css']} but never "
             f"used in markup or JS")
    for cls in sorted(used - css_classes):
        if cls in unstyled_ignore:
            continue
        warn(f"orphan-css: {cls!r} is used in markup/JS but has no CSS rule")


def main():
    data = generate.load_content()
    paths = generate.load_paths()
    template = generate.TEMPLATE_PATH.read_text(encoding="utf-8")
    tags = generate.tag_paths(template)
    langs = generate.locales(paths)
    if len(set(langs)) != len(langs):
        fail(f"routes: duplicate locales in paths.yaml: {langs}")

    check_orphans(tags, data, langs, paths)
    check_parity(data, langs)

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

    check_presence(outputs, data, langs)
    check_seo(outputs, paths, sitemap)
    check_assets(outputs)
    check_valid_html(outputs)

    css_config = load_css_report_config()
    if css_config is None:
        print("check.py: no css_report config "
              f"({CHECK_CONFIG_PATH.name}) — orphan-CSS report skipped")
    else:
        check_orphan_css(outputs, css_config)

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