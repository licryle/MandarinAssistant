#!/usr/bin/env python3
"""Generate one page per route from one template + one multilingual file.

Sources (full design in site/design.md):
  site/template.html        DOM with {{tag}} placeholders
  site/content/i18n.yaml    every translatable leaf, keyed by the route locales
  site/paths.yaml           domain + routes (locales, output paths)

Output: site/public/ (gitignored); check.py validates the output against the
sources (orphans both directions, parity, staleness, presence, SEO).

Usage: python3 site/scripts/generate.py
"""
import json
import re
import shutil
from pathlib import Path

import yaml

SITE = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = SITE / "template.html"
CONTENT_PATH = SITE / "content" / "i18n.yaml"
PATHS_PATH = SITE / "paths.yaml"
PUBLIC_DIR = SITE / "public"

# Assets copied verbatim from site/assets/ into public/ (design.md).
ASSETS_DIR = SITE / "assets"
ASSET_DIRS = ["css", "js", "images", "audio", "fonts"]
ASSET_FILES = ["download.html", "robots.txt", "llms.txt"]


def collapse_ws(text):
    """JSON-LD stores FAQ answers as single-line strings; the HTML keeps the
    source line breaks. One YAML source, two renderings."""
    return re.sub(r"\s+", " ", text).strip()


def load_content():
    return yaml.safe_load(CONTENT_PATH.read_text(encoding="utf-8"))


def load_paths():
    return yaml.safe_load(PATHS_PATH.read_text(encoding="utf-8"))


def locales(paths):
    """Content languages: the route locales, in routes order."""
    return [r["locale"] for r in paths["routes"]]


def route_url(paths, route):
    """Absolute URL of a route: domain + its own path."""
    return paths["domain"] + route["path"]


def hreflang_links(paths):
    """One alternate link per route, identical on every page."""
    return "\n".join(
        f'    <link rel="alternate" hreflang="{r["hreflang"]}" '
        f'href="{route_url(paths, r)}">'
        for r in paths["routes"])


def sitemap_xml(paths):
    """public/sitemap.xml: one <url> per route from paths.yaml."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for r in paths["routes"]:
        lines += ["  <url>",
                  f"    <loc>{route_url(paths, r)}</loc>",
                  f"    <lastmod>{r['lastmod']}</lastmod>",
                  f"    <changefreq>{r['changefreq']}</changefreq>",
                  f"    <priority>{r['priority']}</priority>",
                  "  </url>"]
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def resolve(data, key):
    """Dotted-path lookup into the content tree."""
    node = data
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"i18n key not found: {key!r} (missing {part!r})")
        node = node[part]
    return node


def is_leaf(node, locales):
    """True for a {<locale>: str} leaf — keyed by exactly the route locales,
    the only taggable YAML shape."""
    return isinstance(node, dict) and set(node) == set(locales) \
        and all(isinstance(v, str) for v in node.values())


def build_ma_widgets(data, locale):
    """ma_widgets JSON blob from structured YAML word pairs. animator.js
    consumes it via JSON.parse, so the formatting itself is irrelevant."""
    words = {k: pair[locale] for k, pair in data["ma_widgets"].items()}
    return json.dumps({"words": words}, indent=2, ensure_ascii=False)


def contact_languages(locale, langs):
    """ContactPoint.availableLanguage: the page's own language first."""
    primary = locale.split("-")[0]
    return [primary] + [l for l in langs if l != primary]


def json_array(indent, items):
    """Render a JSON array of scalars exactly as json.dumps(indent=2) would:
    elements at `indent` spaces, the closing bracket at `indent - 2`. Used to
    fill the JSON-LD array slots in template.html so the static block matches
    the previous builder output byte-for-byte."""
    body = ",\n".join(
        " " * indent + json.dumps(item, ensure_ascii=False) for item in items)
    return "[\n" + body + "\n" + " " * (indent - 2) + "]"


def jsonld_values(locale, data, langs):
    """Per-locale values for the JSON-LD array slots in template.html.
    featureList / inLanguage keys sit at column 6 (indent 8); availableLanguage
    sits at column 8 (indent 10). The FAQ answer slots use distinct names from
    the HTML {{faq.aN}} tags because the single substitution pass is
    context-free: JSON-LD needs collapse_ws() while the HTML keeps line breaks.
    """
    return {
        "available_languages": json_array(10, contact_languages(locale, langs)),
        "feature_list": json_array(8, [f[locale] for f in data["feature_list"]]),
        "app_languages": json_array(8, data["app_languages"][locale]),
        **{f"faq_a{i}": collapse_ws(data["faq"][f"a{i}"][locale])
           for i in range(1, 8)},
    }


# Slot names jsonld_values() fills — generator-provided, so check.py exempts
# them from the "template tag must resolve to a content leaf" orphan check.
JSONLD_SLOTS = {"available_languages", "feature_list", "app_languages"} | {
    f"faq_a{i}" for i in range(1, 8)}

# One substitution engine for the whole template. Tags come in two flavors:
# generator-provided (derived from paths.yaml, JSON-LD arrays, ma_widgets) and
# content leaves ({{tag}} -> the i18n.yaml value for the locale).
TAG_RE = re.compile(r"\{\{([\w.-]+)\}\}")
PATH_SLOTS = {"canonical", "og_url", "hreflang_links"}
GENERATOR_SLOTS = PATH_SLOTS | {"ma_widgets"} | JSONLD_SLOTS


def render(locale, data, template, paths, route):
    """Single substitution pass over {{tag}} placeholders."""
    langs = locales(paths)
    path_values = {
        "canonical": route_url(paths, route),
        "og_url": route_url(paths, route),
        "hreflang_links": hreflang_links(paths),
    }
    jsonld_values_ = jsonld_values(locale, data, langs)

    def repl(m):
        name = m.group(1)
        if name == "ma_widgets":
            return build_ma_widgets(data, locale)
        if name in path_values:
            return path_values[name]
        if name in jsonld_values_:
            return jsonld_values_[name]
        node = resolve(data, name)
        if not is_leaf(node, langs):
            raise ValueError(f"tag {{{{{name}}}}}: not a content leaf: {node!r}")
        return node[locale]

    html = TAG_RE.sub(repl, template)
    if TAG_RE.search(html):
        raise ValueError(f"unfilled {{tag}} in {locale} output")
    return html


def render_route(route, data, template, paths):
    return render(route["locale"], data, template, paths, route)


def copy_assets():
    for d in ASSET_DIRS:
        src = ASSETS_DIR / d
        if src.is_dir():
            shutil.copytree(src, PUBLIC_DIR / d, dirs_exist_ok=True)
    for f in ASSET_FILES:
        src = ASSETS_DIR / f
        if src.exists():
            shutil.copy2(src, PUBLIC_DIR / f)


def main():
    data = load_content()
    paths = load_paths()
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if PUBLIC_DIR.exists():
        shutil.rmtree(PUBLIC_DIR)
    PUBLIC_DIR.mkdir(parents=True)
    for route in paths["routes"]:
        html = render_route(route, data, template, paths)
        out = PUBLIC_DIR / route["out"]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
        print(f"wrote {out.relative_to(SITE.parent)} "
              f"({len(html.encode('utf-8'))} bytes)")
    sitemap = sitemap_xml(paths)
    (PUBLIC_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    print(f"wrote {PUBLIC_DIR.name}/sitemap.xml "
          f"({len(sitemap.encode('utf-8'))} bytes, {len(paths['routes'])} routes)")
    copy_assets()
    print(f"assets copied into {PUBLIC_DIR.name}/")


if __name__ == "__main__":
    main()