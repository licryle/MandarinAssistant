"""Unit tests for the substitution engine and the widget/JSON-LD builders."""
import json

import pytest

import check
import generate


@pytest.fixture(scope="module")
def site():
    """The real sources, loaded once for the whole module."""
    data = generate.load_content()
    paths = generate.load_paths()
    template = generate.TEMPLATE_PATH.read_text(encoding="utf-8")
    return data, paths, template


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
        en, fr = render_all(site)["en"], render_all(site)["fr"]
        assert en != fr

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

    def test_route_slots_use_paths_yaml(self, site):
        data, paths, template = site
        for r in paths["routes"]:
            html = generate.render(r["locale"], data, template, paths, r)
            own = paths["domain"] + r["path"]
            assert f'<link rel="canonical" href="{own}">' in html
            assert f'content="{own}"' in html  # og:url


class TestResolveAndLeaves:
    def test_resolve_dotted_key(self, site):
        data = site[0]
        assert generate.is_leaf(generate.resolve(data, "meta.title"))
        assert generate.resolve(data, "nav.locale.en_href")["en"] == "#"

    def test_resolve_missing_key_raises(self, site):
        with pytest.raises(KeyError):
            generate.resolve(site[0], "meta.no_such")

    def test_is_leaf_shapes(self):
        assert generate.is_leaf({"en": "a", "fr": "b"})
        assert not generate.is_leaf({"en": "a", "fr": 2})
        assert not generate.is_leaf({"alt": {"en": "a", "fr": "b"}})
        assert not generate.is_leaf("string")

    def test_yaml_has_no_attr_nesting(self, site):
        """Every non-generator entry is a leaf or a group of en/fr leaves;
        groups may nest (nav.locale, revise.words, testimonials.reviews)."""
        data = site[0]

        def walk(prefix, node):
            if generate.is_leaf(node):
                return
            assert isinstance(node, dict), f"{prefix} is not a group"
            for k, v in node.items():
                walk(f"{prefix}.{k}", v)

        for top, node in data.items():
            if top in check.GENERATOR_KEYS or generate.is_leaf(node):
                continue
            walk(top, node)


class TestMaWidgetsBuilder:
    def test_blob_parses_and_matches_yaml(self, site):
        data = site[0]
        for locale in ("en", "fr"):
            blob = json.loads(generate.build_ma_widgets(data, locale))
            assert blob == {"words": {k: p[locale]
                                      for k, p in data["ma_widgets"].items()}}

    def test_word_order_preserved(self, site):
        data = site[0]
        blob = json.loads(generate.build_ma_widgets(data, "en"))
        assert list(blob["words"]) == list(data["ma_widgets"])

    def test_embedded_script_parses(self, site):
        """The blob inside the rendered page must JSON.parse cleanly."""
        for locale, html in render_all(site).items():
            import re
            m = re.search(r'<script type="application/json" id="ma-widgets">'
                          r"(.*?)</script>", html, re.S)
            assert m, f"{locale}: ma-widgets script not found"
            json.loads(m.group(1))


class TestJsonLdInTemplate:
    """The JSON-LD graph is now static text in template.html; these tests
    validate the rendered output rather than a builder."""

    def test_graph_is_valid_json_with_faq(self, site):
        data = site[0]
        for locale, html in render_all(site).items():
            obj = check.jsonld_of(html)[0]
            assert obj is not None, f"{locale}: JSON-LD block missing/invalid"
            faq = [n for n in obj["@graph"] if "mainEntity" in n][0]
            assert len(faq["mainEntity"]) == 7
            app = [n for n in obj["@graph"] if "featureList" in n][0]
            assert app["inLanguage"] == data["app_languages"][locale]

    def test_faq_answers_single_line(self, site):
        for locale, html in render_all(site).items():
            obj = check.jsonld_of(html)[0]
            faq = [n for n in obj["@graph"] if "mainEntity" in n][0]
            for entity in faq["mainEntity"]:
                assert "\n" not in entity["acceptedAnswer"]["text"]

    def test_jsonld_slots_match_content(self, site):
        """The array/FAQ slots the generator fills must equal the i18n values."""
        data = site[0]
        for locale in ("en", "fr"):
            vals = generate.jsonld_values(locale, data)
            assert json.loads(vals["feature_list"]) == \
                [f[locale] for f in data["feature_list"]]
            assert json.loads(vals["app_languages"]) == \
                data["app_languages"][locale]
            assert json.loads(vals["available_languages"]) == \
                generate.contact_languages(locale)
            for i in range(1, 8):
                assert vals[f"faq_a{i}"] == \
                    generate.collapse_ws(data["faq"][f"a{i}"][locale])
