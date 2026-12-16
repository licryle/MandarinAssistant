#!/usr/bin/env python3
"""Generate one page per route from one template + one multilingual file.

Sources (full design in site/design.md):
  site/template.html        DOM with {{tag}} / {{tag|filter}} placeholders
  site/content/i18n.yaml    taggable leaves, keyed by the route locales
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

# Path-context roots available to every template (derived from paths.yaml,
# never from i18n.yaml).
CONTEXT_KEYS = {"paths", "routes", "route", "locales"}


def collapse_ws(text):
    """JSON-LD stores FAQ answers as single-line strings; the HTML keeps the
    source line breaks. One YAML source, two renderings."""
    return re.sub(r"\s+", " ", text).strip()


# Generic value filters usable in tags as {{path|filter}} (chainable).
FILTERS = {
    "json": lambda v: json.dumps(v, ensure_ascii=False),
    "collapse_ws": collapse_ws,
}

# {{tag}} or {{tag|filter|filter}} — group 1 is the raw tag inner text.
TAG_RE = re.compile(r"\{\{\s*([\w.-]+(?:\s*\|\s*[a-z_]+)*)\s*\}\}")


def load_content():
    return yaml.safe_load(CONTENT_PATH.read_text(encoding="utf-8"))


def load_paths():
    return yaml.safe_load(PATHS_PATH.read_text(encoding="utf-8"))


def locales(paths):
    """Content languages: the route locales, in routes order."""
    return [r["locale"] for r in paths["routes"]]


def locales_ordered(paths, locale):
    """Site locales with the current page's locale first."""
    return [locale] + [l for l in locales(paths) if l != locale]


def route_url(paths, route):
    """Absolute URL of a route: domain + its own path."""
    return paths["domain"] + route["path"]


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
    """Dotted-path lookup into a tree of dicts and lists (list indices are
    numeric path segments, e.g. feature_list.0)."""
    node = data
    for part in key.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() \
                and int(part) < len(node):
            node = node[int(part)]
        else:
            raise KeyError(f"key not found: {key!r} (missing {part!r})")
    return node


def is_leaf(node, locales):
    """True for a {<locale>: str} leaf — keyed by exactly the route locales,
    the only taggable content shape."""
    return isinstance(node, dict) and set(node) == set(locales) \
        and all(isinstance(v, str) for v in node.values())


def path_context(paths, route, locale):
    """Route/path inputs available to every template, from paths.yaml."""
    return {
        "paths": paths,
        "routes": paths["routes"],
        "route": route,
        "locales": locales_ordered(paths, locale),
    }


def tag_value(name, data, paths, route, locale):
    """Resolve a tag path to its string value: a content leaf selected for
    `locale`, or a scalar from the path context."""
    root = path_context(paths, route, locale) \
        if name.split(".", 1)[0] in CONTEXT_KEYS else data
    node = resolve(root, name)
    if is_leaf(node, locales(paths)):
        return node[locale]
    if isinstance(node, str):
        return node
    raise ValueError(f"tag {{{{{name}}}}}: not a content leaf or scalar: "
                     f"{node!r}")


def apply_filters(value, names, name):
    for f in names:
        if f not in FILTERS:
            raise ValueError(f"tag {{{{{name}}}}}: unknown filter {f!r}")
        value = FILTERS[f](value)
    return value


def parse_tag(inner):
    """Split raw tag inner text into (dotted path, [filter names])."""
    parts = [p.strip() for p in inner.split("|")]
    return parts[0], parts[1:]


def tag_paths(template):
    """Base paths of every tag in the template (filters stripped)."""
    return {parse_tag(inner)[0] for inner in TAG_RE.findall(template)}


def render(locale, data, template, paths, route):
    """Single substitution pass over {{tag}} / {{tag|filter}} placeholders."""
    def repl(m):
        name, filters = parse_tag(m.group(1))
        value = tag_value(name, data, paths, route, locale)
        return apply_filters(value, filters, name)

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
