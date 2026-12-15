#!/usr/bin/env python3
"""Generate the EN and FR pages from one template + one bilingual content file.

Sources (full design in site/design.md):
  site/template.html        DOM with data-i18n markers and {{slot}} placeholders
  site/content/i18n.yaml    every translatable key, with en:/fr: entries
  site/paths.yaml           domain + routes (locales, output paths)

Output: site/public/ (gitignored). The committed pages are the reference for
the byte-identity acceptance test until they are replaced by generated output.

Usage: python3 site/scripts/generate.py
"""
import copy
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

# Assets copied verbatim from their current location (site root). Step 6 moves
# them to site/assets/ and updates this list.
ASSET_DIRS = ["css", "js", "images", "audio", "fonts"]
ASSET_FILES = ["download.html", "robots.txt", "llms.txt"]

VOID_ELEMENTS = frozenset([
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
])

# Locale-invariant JSON-LD skeleton: the current EN page graph, transcribed
# verbatim. Locale-dependent fields are overwritten per locale in
# build_jsonld(); everything else (@ids, URLs, offers, brand, contact points,
# image metadata) is invariant across locales.
JSONLD_SKELETON = json.loads(r'''
{
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": "https://mandarinassistant.com/#website",
      "url": "https://mandarinassistant.com/",
      "name": "Mandarin Assistant HSK",
      "alternateName": "Mandarin Assistant",
      "inLanguage": "en",
      "publisher": {
        "@id": "https://mandarinassistant.com/#organization"
      }
    },
    {
      "@type": "Organization",
      "@id": "https://mandarinassistant.com/#organization",
      "name": "Mandarin Assistant HSK Widget",
      "url": "https://mandarinassistant.com/",
      "email": "support@vertex8.net",
      "logo": {
        "@type": "ImageObject",
        "url": "https://mandarinassistant.com/images/apple-touch-icon.webp"
      },
      "contactPoint": {
        "@type": "ContactPoint",
        "email": "support@vertex8.net",
        "contactType": "customer support",
        "availableLanguage": [
          "fr",
          "en"
        ]
      },
      "sameAs": [
        "https://github.com/licryle/MandarinAssistant",
        "https://www.reddit.com/r/MandarinAssistant/",
        "https://play.google.com/store/apps/details?id=fr.berliat.hskwidget",
        "https://apps.apple.com/us/app/mandarin-assistant-hsk-widget/id6801617407"
      ]
    },
    {
      "@type": [
        "SoftwareApplication",
        "MobileApplication"
      ],
      "@id": "https://mandarinassistant.com/#app",
      "name": "Mandarin Assistant HSK",
      "alternateName": "Mandarin Assistant HSK Widget",
      "applicationCategory": "EducationalApplication",
      "applicationSubCategory": "Language Learning",
      "operatingSystem": "Android, iOS",
      "url": "https://mandarinassistant.com/",
      "downloadUrl": "https://mandarinassistant.com/download.html",
      "softwareHelp": "https://mandarinassistant.com/#faq",
      "description": "Mandarin Assistant HSK is an Android and iOS app for learning Mandarin: a Chinese-English dictionary, HSK lists, OCR, a home screen widget and Anki sync. It works offline, requires no account, and is free on Android.",
      "featureList": [
        "Chinese-English dictionary",
        "HSK lists and custom lists",
        "OCR for text and photos",
        "Home screen widget",
        "Anki sync",
        "Offline factionality",
        "No account required",
        "Local or Google Drive backup"
      ],
      "inLanguage": [
        "en",
        "fr",
        "es",
        "zh-Hans"
      ],
      "isAccessibleForFree": true,
      "brand": {
        "@type": "Brand",
        "name": "Mandarin Assistant HSK Widget"
      },
      "offers": [
        {
          "@type": "Offer",
          "price": "0",
          "priceCurrency": "EUR",
          "availability": "https://schema.org/InStock",
          "url": "https://play.google.com/store/apps/details?id=fr.berliat.hskwidget"
        },
        {
          "@type": "Offer",
          "price": "2.00",
          "priceCurrency": "USD",
          "availability": "https://schema.org/InStock",
          "url": "https://apps.apple.com/us/app/mandarin-assistant-hsk-widget/id6801617407"
        }
      ],
      "screenshot": [
        "https://mandarinassistant.com/images/fr/screenshot-2.png"
      ],
      "image": "https://mandarinassistant.com/images/og-image.webp",
      "publisher": {
        "@id": "https://mandarinassistant.com/#organization"
      },
      "sameAs": [
        "https://github.com/licryle/MandarinAssistant",
        "https://www.reddit.com/r/MandarinAssistant/",
        "https://play.google.com/store/apps/details?id=fr.berliat.hskwidget",
        "https://apps.apple.com/us/app/mandarin-assistant-hsk-widget/id6801617407"
      ]
    },
    {
      "@type": "FAQPage",
      "@id": "https://mandarinassistant.com/#faq",
      "url": "https://mandarinassistant.com/#faq",
      "isPartOf": {
        "@id": "https://mandarinassistant.com/#webpage"
      },
      "mainEntity": [
        {
          "@type": "Question",
          "name": "Can I use Mandarin Assistant offline?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "Yes. Mandarin Assistant works quickly and offline: search, save and review vocabulary without an internet connection. Only optional Google Drive backups require an internet connection."
          }
        },
        {
          "@type": "Question",
          "name": "What happens when I change phones?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "Mandarin Assistant includes a backup feature, either locally or to Google Drive. It also makes it easy to transfer your notes and lists to another device or share them with a friend!"
          }
        },
        {
          "@type": "Question",
          "name": "Does Mandarin Assistant access my information?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "No. Mandarin Assistant runs entirely on your device unless you choose to back up to Google Drive. However, Mandarin Assistant collects an anonymous usage report to help improve the app. It is limited to actions performed or crashes, the type of phone, and the country of use. For more information, see our privacy policy or review the source code — everything is fully transparent."
          }
        },
        {
          "@type": "Question",
          "name": "Where do the dictionary definitions come from?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "The English definitions come from the world’s most widely used open-source dictionary, CC-CEDict, licensed under Creative Commons BY-SA 4.0. The French definitions are 40% sourced from the open-source CFDict dictionary, licensed under Creative Commons BY-SA 3.0, and 60% generated by an LLM. HSK Level 3 definitions, collocations, examples, antonyms and synonyms were generated locally by an LLM, primarily Qwen 3.8B."
          }
        },
        {
          "@type": "Question",
          "name": "What should I do if I find a bug, an error, or have a suggestion?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "Contact us directly at support@vertex8.net"
          }
        },
        {
          "@type": "Question",
          "name": "How much does it cost?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "The app is free on Android, as Google does not charge an annual fee. However, it is the result of countless nights of passionate work, and donations are welcome. On iOS, the price is modest — aroad USD 2.00 — to help cover Apple's USD 100 annual fee."
          }
        },
        {
          "@type": "Question",
          "name": "Can I use Mandarin Assistant on my computer?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "For now, Mandarin Assistant is only supported on Android and iOS. Emulators or screen mirroring may help you work aroad this limitation, but they are not officially supported."
          }
        }
      ]
    },
    {
      "@type": "WebPage",
      "@id": "https://mandarinassistant.com/#webpage",
      "url": "https://mandarinassistant.com/",
      "name": "Mandarin Assistant HSK — offline Chinese dictionary with OCR and Anki flashcards",
      "description": "Chinese-English dictionary, HSK lists, OCR and Anki: Mandarin Assistant, the app for learning Mandarin. Free on Android, offline, no account required.",
      "inLanguage": "en",
      "isPartOf": {
        "@id": "https://mandarinassistant.com/#website"
      },
      "about": {
        "@id": "https://mandarinassistant.com/#app"
      },
      "datePublished": "2026-11-11",
      "dateModified": "2026-11-12",
      "primaryImageOfPage": {
        "@id": "https://mandarinassistant.com/#primaryimage"
      }
    },
    {
      "@type": "ImageObject",
      "@id": "https://mandarinassistant.com/#primaryimage",
      "url": "https://mandarinassistant.com/images/og-image.webp",
      "width": 4800,
      "height": 2520,
      "caption": "Mandarin Assistant HSK: Chinese dictionary, widget and Anki review"
    }
  ]
}
''')


def collapse_ws(text):
    """JSON-LD stores FAQ answers as single-line strings; the HTML keeps the
    source line breaks. One YAML source, two renderings."""
    return re.sub(r"\s+", " ", text).strip()


def load_content():
    return yaml.safe_load(CONTENT_PATH.read_text(encoding="utf-8"))


def load_paths():
    return yaml.safe_load(PATHS_PATH.read_text(encoding="utf-8"))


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
    """public/sitemap.xml: every route from paths.yaml, including /fr/."""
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


def entry_shape(node):
    """Classify a leaf: 'html' for {en, fr} string values (innerHTML mode),
    'attr' for {attr_name: {en, fr}} values (attribute mode). None = not a leaf."""
    if isinstance(node, dict) and set(node) == {"en", "fr"} \
            and all(isinstance(v, str) for v in node.values()):
        return "html"
    if isinstance(node, dict) and node \
            and all(isinstance(v, dict) and set(v) == {"en", "fr"}
                    for v in node.values()):
        return "attr"
    return None


def find_tag_end(html, start):
    """Index just past the '>' closing the tag that starts at `start`.
    '>' inside quoted attribute values does not close the tag."""
    quote = None
    i = start
    while i < len(html):
        c = html[i]
        if quote:
            if c == quote:
                quote = None
        elif c in ("'", '"'):
            quote = c
        elif c == ">":
            return i + 1
        i += 1
    raise ValueError(f"unterminated tag at offset {start}")


def inner_span(html, open_end, tag):
    """(content_start, content_end) for the element whose open tag ends at
    `open_end`; nested opens/closes of `tag` are matched by depth."""
    depth = 1
    for m in re.finditer(r"<(/?)%s(?=[\s/>])" % re.escape(tag), html[open_end:]):
        if m.group(1):
            depth -= 1
            if depth == 0:
                return open_end, open_end + m.start()
        else:
            depth += 1
    raise ValueError(f"no closing </{tag}> found for marker element")


def inject_markers(html, locale, data):
    """Set content/attributes of every data-i18n marker to the locale values.
    Duplicate markers (desktop + mobile nav) are all replaced."""
    edits = []
    for m in re.finditer(r'data-i18n="([^"]+)"', html):
        key = m.group(1)
        node = resolve(data, key)
        shape = entry_shape(node)
        if shape is None:
            raise ValueError(f"marker {key!r}: unexpected YAML shape: {node!r}")
        tag_start = html.rfind("<", 0, m.start())
        tag_name = re.match(r"<([a-zA-Z][\w-]*)", html[tag_start:]).group(1)
        open_end = find_tag_end(html, tag_start)
        if shape == "html":
            if tag_name in VOID_ELEMENTS:
                raise ValueError(f"marker {key!r}: html mode on void <{tag_name}>")
            if html[open_end - 2:open_end] == "/>":
                raise ValueError(f"marker {key!r}: html mode on self-closed <{tag_name}>")
            _, content_end = inner_span(html, open_end, tag_name)
            edits.append((open_end, content_end, node[locale]))
        else:
            for attr, pair in node.items():
                value = pair[locale]
                # (?<![\w-]) prevents matching a suffix of a longer
                # attribute name (e.g. "href" inside data-href="...").
                am = re.search(r"(?<![\w-])" + re.escape(attr) + r'="[^"]*"',
                               html[tag_start:open_end])
                if am:
                    edits.append((tag_start + am.start(), tag_start + am.end(),
                                  f'{attr}="{value}"'))
                else:
                    edits.append((open_end - 1, open_end - 1,
                                  f' {attr}="{value}"'))
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        html = html[:start] + replacement + html[end:]
    return html


def strip_markers(html):
    """Remove marker attributes so they never leak into published output."""
    return re.sub(r' data-i18n="[^"]*"', "", html)


def contact_languages(locale):
    """ContactPoint.availableLanguage: the page's own language first."""
    primary = locale.split("-")[0]
    langs = ["en", "fr"]
    return [primary] + [l for l in langs if l != primary]


def build_jsonld(locale, data):
    """Compose the JSON-LD graph for `locale`: invariant skeleton + per-locale
    fields from meta / app_description / features / app_languages / faq."""
    obj = copy.deepcopy(JSONLD_SKELETON)
    meta = data["meta"]
    for node in obj["@graph"]:
        types = node.get("@type")
        if not isinstance(types, list):
            types = [types]
        if "featureList" in node:                    # SoftwareApplication
            node["description"] = data["app_description"][locale]
            node["featureList"] = [f[locale] for f in data["features"]]
            node["inLanguage"] = data["app_languages"][locale]
        elif "mainEntity" in node:                   # FAQPage
            for i, entity in enumerate(node["mainEntity"], start=1):
                entity["name"] = data["faq"][f"q{i}"][locale]
                entity["acceptedAnswer"]["text"] = \
                    collapse_ws(data["faq"][f"a{i}"][locale])
        elif "caption" in node:                      # ImageObject (social card)
            node["caption"] = meta["og_image_alt"][locale]
        elif "contactPoint" in node:                 # Organization
            node["contactPoint"]["availableLanguage"] = contact_languages(locale)
        elif "WebSite" in types:
            node["inLanguage"] = meta["lang"][locale]
        elif "WebPage" in types:
            node["name"] = meta["title"][locale]
            node["description"] = meta["description"][locale]
            node["inLanguage"] = meta["lang"][locale]
    return obj


def fill_jsonld(html, locale, data):
    block = ('    <script type="application/ld+json" id="seo-jsonld">\n'
             + json.dumps(build_jsonld(locale, data), indent=2,
                          ensure_ascii=False)
             + "\n</script>")
    return html.replace("{{jsonld}}", block)


# Slots derived from paths.yaml (not from content/i18n.yaml).
PATH_SLOTS = {"canonical", "og_url", "hreflang_links"}


def fill_slots(html, locale, data, paths, route):
    """{{slot}} placeholders: meta.* keys map 1:1 (design.md); canonical /
    og:url / hreflang alternates come from paths.yaml + this route."""
    path_values = {
        "canonical": route_url(paths, route),
        "og_url": route_url(paths, route),
        "hreflang_links": hreflang_links(paths),
    }

    def repl(m):
        name = m.group(1)
        if name in PATH_SLOTS:
            return path_values[name]
        return data["meta"][name][locale]
    return re.sub(r"\{\{(\w+)\}\}", repl, html)


def render(locale, data, template, paths, route):
    """Full pipeline for one locale: JSON-LD, head slots, body markers, strip."""
    html = fill_jsonld(template, locale, data)
    html = fill_slots(html, locale, data, paths, route)
    html = inject_markers(html, locale, data)
    html = strip_markers(html)
    leftover = re.findall(r"\{\{\w+\}\}", html)
    if leftover:
        raise ValueError(f"unfilled slots in {locale} output: {leftover}")
    if "data-i18n=" in html:
        raise ValueError(f"marker leaked into {locale} output")
    return html


def render_route(route, data, template, paths):
    return render(route["locale"], data, template, paths, route)


def copy_assets():
    for d in ASSET_DIRS:
        src = SITE / d
        if src.is_dir():
            shutil.copytree(src, PUBLIC_DIR / d, dirs_exist_ok=True)
    for f in ASSET_FILES:
        src = SITE / f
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