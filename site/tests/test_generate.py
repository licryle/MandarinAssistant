"""Unit tests for the substitution engine and rendered JSON/JSON-LD."""
import json
import re

import pytest

import check
import generate


def pipeline_template(data, paths):
    """Synthetic template covering the same tag surface as template.html,
    with arrays unrolled from the real content's shapes. Tests never read
    site/template.html; the real pipeline is validated end-to-end by
    check.main() (test_check.py)."""
    def tag(path, *filters):
        """One {{path|filter}} placeholder, exactly as a template carries it."""
        inner = path + "".join("|" + f for f in filters)
        return "{{" + inner + "}}"

    n = len(paths["routes"])
    alternates = "\n".join(
        '<link rel="alternate" hreflang="' + tag(f"routes.{i}.hreflang")
        + '" href="' + tag("paths.domain") + tag(f"routes.{i}.path")
        + '">' for i in range(n))
    features = ", ".join(tag(f"feature_list.{i}", "json")
                         for i in range(len(data["feature_list"])))
    languages = ", ".join(tag(f"app_languages.{i}", "json")
                          for i in range(len(data["app_languages"])))
    locales = ", ".join(tag(f"locales.{i}", "json") for i in range(n))
    widgets = ", ".join('"' + key + '": ' + tag(f"ma_widgets.{key}", "json")
                        for key in data["ma_widgets"])
    # FAQ convention: q1..q7 / a1..a7 (design.md).
    entities = ",\n      ".join(
        '{"@type": "Question", "name": ' + tag(f"faq.q{i}", "json")
        + ', "acceptedAnswer": {"@type": "Answer", "text": '
        + tag(f"faq.a{i}", "collapse_ws", "json") + '}}'
        for i in range(1, 8))
    jsonld = (
        '<script type="application/ld+json" id="seo-jsonld">\n'
        '{"@context": "https://schema.org", "@graph": [\n'
        '{"@type": "SoftwareApplication", "description": '
        + tag("app_description", "json")
        + ', "featureList": [' + features + '], '
        + '"inLanguage": [' + languages + ']},\n'
        '{"@type": "FAQPage", "mainEntity": [\n      ' + entities + '\n'
        + ']}]}</script>')
    return (
        '<link rel="canonical" href="' + tag("paths.domain")
        + tag("route.path") + '">'
        '<meta property="og:url" content="' + tag("paths.domain")
        + tag("route.path") + '">'
        + alternates
        + '<h1>' + tag("meta.title") + '</h1>'
        + '<p>locales: [' + locales + ']</p>'
        + jsonld
        + '<script type="application/json" id="ma-widgets">'
        + '{"words": {' + widgets + '}}</script>')


@pytest.fixture(scope="module")
def site():
    """Real content + paths, rendered through a synthetic template."""
    data = generate.load_content()
    paths = generate.load_paths()
    return data, paths, pipeline_template(data, paths)


def render_all(site):
    data, paths, template = site
    return {r["locale"]: generate.render(r["locale"], data, template, paths, r)
            for r in paths["routes"]}


class TestSubstitutionEngine:
    def test_tag_regex_accepts_dots_and_hyphens(self):
        found = generate.TAG_RE.findall(
            "{{meta.title}} {{nav.locale.en_href}} {{ma_widgets}} {{ni-hao}}")
        assert found == ["meta.title", "nav.locale.en_href",
                         "ma_widgets", "ni-hao"]

    def test_tag_paths_strip_filters(self):
        tags = generate.tag_paths(
            "{{meta.title}} {{faq.a3|collapse_ws|json}} {{locales.0|json}}")
        assert tags == {"meta.title", "faq.a3", "locales.0"}

    def test_no_tags_survive_render(self, site):
        for locale, html in render_all(site).items():
            assert not generate.TAG_RE.search(html), f"{locale}: unfilled tag"

    def test_render_is_idempotent(self, site):
        data, paths, template = site
        for r in paths["routes"]:
            a = generate.render(r["locale"], data, template, paths, r)
            b = generate.render(r["locale"], data, template, paths, r)
            assert a == b

    def test_locales_differ(self, site):
        outs = render_all(site)
        assert len(set(outs.values())) == len(outs)

    def test_unknown_tag_raises_keyerror(self, site):
        data, paths, template = site
        route = paths["routes"][0]
        with pytest.raises(KeyError):
            generate.render(route["locale"], data,
                            template + "{{no_such_key}}", paths, route)

    def test_non_leaf_tag_raises_valueerror(self, site):
        # {{meta}} is a group, not a leaf: the engine must refuse it.
        data, paths, template = site
        route = paths["routes"][0]
        with pytest.raises(ValueError):
            generate.render(route["locale"], data,
                            template + "{{meta}}", paths, route)

    def test_filters_collapse_ws_and_json_escape(self, site):
        _, paths, _ = site
        route = paths["routes"][0]
        data = {"x": {"en": 'line1\n  "quoted"', "fr": "deux"}}
        html = generate.render("en", data, "{{x|collapse_ws|json}}",
                               paths, route)
        assert html == '"line1 \\"quoted\\""'

    def test_unknown_filter_raises_valueerror(self, site):
        data, paths, _ = site
        route = paths["routes"][0]
        with pytest.raises(ValueError):
            generate.render(route["locale"], data, "{{meta.title|nope}}",
                            paths, route)

    def test_route_slots_use_paths_yaml(self, site):
        data, paths, template = site
        for r in paths["routes"]:
            html = generate.render(r["locale"], data, template, paths, r)
            own = paths["domain"] + r["path"]
            assert f'<link rel="canonical" href="{own}">' in html
            assert f'content="{own}"' in html  # og:url


class TestResolveAndLeaves:
    def test_resolve_dotted_key(self, site):
        data, paths, _ = site
        assert generate.is_leaf(generate.resolve(data, "meta.title"),
                                generate.locales(paths))
        assert generate.resolve(data, "nav.locale.en_href")["en"] == "#"

    def test_resolve_list_index(self, site):
        data, paths, _ = site
        locales = generate.locales(paths)
        assert generate.resolve(data, "feature_list.0") == \
            data["feature_list"][0]
        assert generate.is_leaf(generate.resolve(data, "feature_list.0"),
                                locales)
        assert generate.resolve(data, "app_languages.3") == \
            data["app_languages"][3]
        assert generate.resolve(data, "ma_widgets.ni-hao") == \
            data["ma_widgets"]["ni-hao"]

    def test_resolve_missing_key_raises(self, site):
        with pytest.raises(KeyError):
            generate.resolve(site[0], "meta.no_such")
        with pytest.raises(KeyError):
            generate.resolve(site[0], "feature_list.99")

    def test_is_leaf_shapes(self):
        en_fr = ["en", "fr"]
        assert generate.is_leaf({"en": "a", "fr": "b"}, en_fr)
        assert not generate.is_leaf({"en": "a", "fr": 2}, en_fr)
        assert not generate.is_leaf({"alt": {"en": "a", "fr": "b"}}, en_fr)
        assert not generate.is_leaf("string", en_fr)
        # A leaf must be keyed by exactly the route locales.
        assert not generate.is_leaf({"en": "a", "fr": "b"},
                                    ["en", "fr", "de"])

    def test_yaml_is_only_leaves_and_groups(self, site):
        """Every content node is a leaf or a group (dict/list) of leaves;
        lists hold indexed leaves (feature_list.0, app_languages.0)."""
        data, paths, _ = site
        locales = generate.locales(paths)

        def walk(prefix, node):
            if generate.is_leaf(node, locales):
                return
            assert isinstance(node, (dict, list)), f"{prefix} is malformed"
            if isinstance(node, dict):
                for k, v in node.items():
                    walk(f"{prefix}.{k}", v)
            else:
                for i, v in enumerate(node):
                    walk(f"{prefix}.{i}", v)

        for top, node in data.items():
            walk(top, node)


class TestJsonLdInTemplate:
    """The JSON-LD graph and JSON blob are static text in template.html;
    these tests validate the rendered output rather than a builder."""

    def test_graph_is_valid_json_with_faq(self, site):
        data = site[0]
        for locale, html in render_all(site).items():
            obj = check.jsonld_of(html)[0]
            assert obj is not None, f"{locale}: JSON-LD block missing/invalid"
            faq = [n for n in obj["@graph"] if "mainEntity" in n][0]
            assert len(faq["mainEntity"]) == 7
            app = [n for n in obj["@graph"] if "featureList" in n][0]
            assert app["inLanguage"] == \
                [leaf[locale] for leaf in data["app_languages"]]

    def test_faq_answers_single_line(self, site):
        for locale, html in render_all(site).items():
            obj = check.jsonld_of(html)[0]
            faq = [n for n in obj["@graph"] if "mainEntity" in n][0]
            for entity in faq["mainEntity"]:
                assert "\n" not in entity["acceptedAnswer"]["text"]

    def test_jsonld_values_match_content(self, site):
        data, paths, template = site
        for route in paths["routes"]:
            loc = route["locale"]
            html = generate.render(loc, data, template, paths, route)
            graph = check.jsonld_of(html)[0]["@graph"]
            faq = [n for n in graph if "mainEntity" in n][0]
            for i, entity in enumerate(faq["mainEntity"], start=1):
                assert entity["name"] == data["faq"][f"q{i}"][loc]
                assert entity["acceptedAnswer"]["text"] == \
                    generate.collapse_ws(data["faq"][f"a{i}"][loc])
            app = [n for n in graph if "featureList" in n][0]
            assert app["description"] == data["app_description"][loc]
            assert app["featureList"] == \
                [leaf[loc] for leaf in data["feature_list"]]
            assert app["inLanguage"] == \
                [leaf[loc] for leaf in data["app_languages"]]

    def test_ma_widgets_blob_parses_and_matches_yaml(self, site):
        data = site[0]
        for locale, html in render_all(site).items():
            m = re.search(r'<script type="application/json" id="ma-widgets">'
                          r"(.*?)</script>", html, re.S)
            assert m, f"{locale}: ma-widgets script not found"
            blob = json.loads(m.group(1))
            assert blob == {"words": {k: p[locale]
                                      for k, p in data["ma_widgets"].items()}}
            assert list(blob["words"]) == list(data["ma_widgets"])


def smoke_paths(langs):
    """Synthetic paths.yaml with one route per language."""
    routes = []
    for i, loc in enumerate(langs):
        first = i == 0
        routes.append({
            "path": "/" if first else f"/{loc}/",
            "locale": loc,
            "out": "index.html" if first else f"{loc}/index.html",
            "hreflang": loc,
            "lastmod": "2026-01-01",
            "changefreq": "monthly",
            "priority": 1.0,
        })
    return {"domain": "https://example.test", "routes": routes}


def smoke_content(langs):
    """Minimal complete content tree keyed by every language."""
    leaf = {loc: f"{loc}-value" for loc in langs}
    return {
        "meta": {"title": leaf},
        "ma_widgets": {"ni-hao": leaf},
        "feature_list": [leaf],
        "app_languages": [dict(leaf) for _ in langs],
        "faq": {f"q{i}": leaf for i in range(1, 8)}
        | {f"a{i}": leaf for i in range(1, 8)},
    }


def smoke_template(langs):
    """Unrolled template with one tag line per route/locale, as in
    template.html (no loops in the engine)."""
    routes = "\n".join(
        f'<link rel="alternate" hreflang="{{{{routes.{i}.hreflang}}}}" '
        f'href="{{{{paths.domain}}}}{{{{routes.{i}.path}}}}">'
        for i in range(len(langs)))
    locales = "[" + ", ".join(
        f"{{{{locales.{i}|json}}}}" for i in range(len(langs))) + "]"
    return (
        f'<link rel="canonical" href="{{{{paths.domain}}}}{{{{route.path}}}}">'
        '<meta property="og:url" content="{{paths.domain}}{{route.path}}">'
        f"{routes}"
        "<h1>{{meta.title}}</h1>"
        '<script type="application/json" id="ma-widgets">'
        '{"words": {"ni-hao": {{ma_widgets.ni-hao|json}}}}</script>'
        f"<p>locales: {locales}</p>"
    )


class TestMultiLocaleRoutes:
    """The pipeline is locale-count agnostic: languages come from paths.yaml,
    so a third route (de) renders with no generator change."""

    LANGS = ["en", "fr", "de"]

    def test_three_locales_render(self):
        paths = smoke_paths(self.LANGS)
        data = smoke_content(self.LANGS)
        template = smoke_template(self.LANGS)
        html = {r["locale"]: generate.render(r["locale"], data,
                                             template, paths, r)
                for r in paths["routes"]}
        assert set(html) == set(self.LANGS)
        for loc in self.LANGS:
            assert f"<h1>{loc}-value</h1>" in html[loc]
            want = generate.locales_ordered(paths, loc)
            assert f"locales: {json.dumps(want)}" in html[loc]
        assert len(set(html.values())) == len(html)

    def test_available_languages_primary_first(self):
        paths = smoke_paths(self.LANGS)
        assert generate.locales_ordered(paths, "de") == ["de", "en", "fr"]
        route = paths["routes"][2]
        ctx = generate.path_context(paths, route, "de")
        assert ctx["locales"] == ["de", "en", "fr"]

    def test_sitemap_covers_all_routes(self):
        paths = smoke_paths(self.LANGS)
        xml = generate.sitemap_xml(paths)
        for r in paths["routes"]:
            assert f"<loc>https://example.test{r['path']}</loc>" in xml

    def test_leaf_missing_a_route_locale_is_rejected(self):
        paths = smoke_paths(self.LANGS)
        data = smoke_content(self.LANGS)
        template = smoke_template(self.LANGS)
        data["meta"]["title"] = {"en": "a", "fr": "b"}
        route = paths["routes"][2]
        with pytest.raises(ValueError):
            generate.render("de", data, template, paths, route)
