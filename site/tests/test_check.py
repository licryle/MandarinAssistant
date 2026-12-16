"""Unit tests for the checker: tag balance, leaf collection, CSS tokens, the
config-driven orphan-CSS report, and an end-to-end run of every blocking
check in memory. No test reads site/template.html — the real pipeline is
covered end-to-end by check.main() in TestEndToEnd."""
import pytest

import check
import generate

CSS_PATH = generate.ASSETS_DIR / "css" / "site.css"
JS_PATH = generate.ASSETS_DIR / "js" / "animator.js"


@pytest.fixture(autouse=True)
def clean_globals():
    """check.py accumulates into module globals; isolate each test."""
    check.PROBLEMS.clear()
    check.WARNINGS.clear()
    yield
    check.PROBLEMS.clear()
    check.WARNINGS.clear()


def balance(html):
    parser = check.TagBalanceParser()
    parser.feed(html)
    parser.close()
    return parser.report()


class TestTagBalance:
    def test_balanced_document(self):
        assert balance("<div><p>ok</p></div>") == []

    def test_void_and_self_closed_tags(self):
        html = ("<img src='a'/><br><hr>"
                "<svg><path d='M0 0'/><circle cx='1' cy='1' r='2'/></svg>")
        assert balance(html) == []

    def test_script_content_is_not_markup(self):
        # JS comparison operators inside <script> must not confuse the parser.
        assert balance("<script>if (a < b) { x(); }</script>") == []

    def test_mismatch_is_reported(self):
        errors = balance("<div><span>x</div>")
        assert any("does not close" in e for e in errors)

    def test_unclosed_is_reported(self):
        assert any("unclosed" in e for e in balance("<div><p>x</p>"))

    def test_stray_close_is_reported(self):
        assert any("stray" in e for e in balance("</div>"))


def site_locales():
    """The content languages derived from paths.yaml routes."""
    return generate.locales(generate.load_paths())


class TestLeafCollection:
    def test_groups_are_flattened_to_dotted_leaves(self):
        leaves = check.collect_leaves(generate.load_content(), site_locales())
        assert "meta.title" in leaves
        assert "faq.q1" in leaves
        assert "nav.locale.en_href" in leaves

    def test_list_items_are_indexed_leaves(self):
        leaves = set(check.collect_leaves(generate.load_content(),
                                         site_locales()))
        assert "feature_list.0" in leaves
        assert "app_languages.3" in leaves
        assert "ma_widgets.ni-hao" in leaves

    def test_every_collected_leaf_resolves(self):
        data = generate.load_content()
        locs = site_locales()
        for leaf in check.collect_leaves(data, locs):
            assert generate.is_leaf(check.resolve(data, leaf), locs)


class TestOrphans:
    def test_matching_leaves_and_context_tags_pass(self):
        data = generate.load_content()
        paths = generate.load_paths()
        locs = site_locales()
        tags = set(check.collect_leaves(data, locs)) | {
            "paths.domain", "route.path", "routes.0.hreflang", "locales.0"}
        check.check_orphans(tags, data, locs, paths)
        assert check.PROBLEMS == []

    def test_unknown_content_tag_is_reported(self):
        data = generate.load_content()
        paths = generate.load_paths()
        locs = site_locales()
        tags = set(check.collect_leaves(data, locs)) | {"ma_widgets.no-word"}
        check.check_orphans(tags, data, locs, paths)
        assert any("orphan tag" in p and "ma_widgets.no-word" in p
                   for p in check.PROBLEMS)

    def test_unresolved_context_tag_is_reported(self):
        data = generate.load_content()
        paths = generate.load_paths()
        locs = site_locales()
        tags = set(check.collect_leaves(data, locs)) | {"routes.9.hreflang"}
        check.check_orphans(tags, data, locs, paths)
        assert any("orphan tag" in p and "routes.9.hreflang" in p
                   for p in check.PROBLEMS)

    def test_unreferenced_content_leaf_is_reported(self):
        data = generate.load_content()
        paths = generate.load_paths()
        locs = site_locales()
        tags = set(check.collect_leaves(data, locs)) - {"meta.title"}
        check.check_orphans(tags, data, locs, paths)
        assert any("orphan content" in p and "meta.title" in p
                   for p in check.PROBLEMS)


class TestMultiLocaleParity:
    """Parity checks follow the route locales, not a hardcoded en/fr pair."""

    LANGS = ["en", "fr", "de"]

    def parity_data(self, langs):
        leaf = {loc: f"{loc}-value" for loc in langs}
        return {
            "meta": {"title": leaf},
            "feature_list": [leaf],
            "app_languages": [dict(leaf)],
            "ma_widgets": {"ni-hao": leaf},
        }

    def test_three_locale_content_passes(self):
        check.check_parity(self.parity_data(self.LANGS), self.LANGS)
        assert check.PROBLEMS == []

    def test_missing_third_locale_is_reported(self):
        data = self.parity_data(self.LANGS)
        del data["app_languages"][0]["de"]
        check.check_parity(data, self.LANGS)
        assert any("app_languages.0" in p for p in check.PROBLEMS)

    def test_empty_value_is_reported(self):
        data = self.parity_data(self.LANGS)
        data["meta"]["title"]["fr"] = ""
        check.check_parity(data, self.LANGS)
        assert any("meta.title" in p and "fr" in p for p in check.PROBLEMS)

    def test_duplicate_route_locales_are_rejected(self, monkeypatch):
        paths = generate.load_paths()
        dup = {"domain": paths["domain"], "routes": paths["routes"] + [
            dict(paths["routes"][0], path="/en/", out="en/index.html")]}
        monkeypatch.setattr(generate, "load_paths", lambda: dup)
        with pytest.raises(SystemExit):
            check.main()
        assert any("duplicate locales" in p for p in check.PROBLEMS)


class TestCssTokens:
    def test_url_noise_is_not_a_class(self):
        tokens = check.css_class_tokens(CSS_PATH)
        assert "org" not in tokens
        assert "w3" not in tokens
        assert "woff2" not in tokens
        assert "hero__sticker--1" in tokens  # a real class is picked up

    def test_js_tokens_include_runtime_classes(self):
        tokens = check.js_class_tokens(JS_PATH)
        assert {"is-open", "is-closed", "framer-text",
                "clone-item", "preparer__phone-frame-1"} <= tokens


class TestOrphanCssReport:
    """The report is driven entirely by its config (the css_report section
    of site/check.yaml): source paths + ignore lists. check.py holds no
    site-specific constants; an absent config skips the report."""

    def write_sources(self, tmp_path, monkeypatch, dead_css=False):
        """Synthetic CSS/JS pair in a temp dir; SITE is repointed there so
        config paths stay relative to site/, as in the real layout.
        `dead_css` adds a CSS class that nothing uses (an orphan)."""
        monkeypatch.setattr(generate, "SITE", tmp_path)
        css = (".used { color: red }\n"
               ".js-used { color: red }\n"
               ".runtime-state { color: blue }\n"
               ".framer-runtime { color: blue }\n")
        if dead_css:
            css += ".dead-css { color: green }\n"
        (tmp_path / "site.css").write_text(css)
        (tmp_path / "app.js").write_text(
            "document.querySelectorAll('.js-used');\n")
        return {
            "css": "site.css",
            "js": "app.js",
            "css_runtime_ignore": ["runtime-state"],
            "css_runtime_ignore_prefixes": ["framer-"],
            "html_unstyled_ignore": ["unstyled-hook"],
        }

    def test_orphans_reported_and_ignores_applied(self, tmp_path, monkeypatch):
        # js-used counts as used via app.js; runtime-state/framer-runtime
        # are CSS-only runtime classes covered by the ignore lists.
        config = self.write_sources(tmp_path, monkeypatch, dead_css=True)
        outputs = {"en": '<div class="used unstyled-hook dead-html"></div>'}
        check.check_orphan_css(outputs, config)
        reported = {w.split("'")[1] for w in check.WARNINGS}
        assert reported == {"dead-css", "dead-html"}

    def test_clean_pair_produces_no_warnings(self, tmp_path, monkeypatch):
        config = self.write_sources(tmp_path, monkeypatch)
        outputs = {"en": '<div class="used unstyled-hook"></div>'}
        check.check_orphan_css(outputs, config)
        assert check.WARNINGS == []


class TestCheckConfig:
    def test_absent_config_skips_the_report(self, tmp_path, monkeypatch,
                                            capsys):
        monkeypatch.setattr(check, "CHECK_CONFIG_PATH",
                            tmp_path / "absent.yaml")
        assert check.load_css_report_config() is None
        try:
            check.main()
        except SystemExit as e:  # main() exits 1 only when problems exist
            pytest.fail(f"check.main() failed (exit {e.code}): "
                        f"{check.PROBLEMS}")
        assert "orphan-CSS report skipped" in capsys.readouterr().out

    def test_real_config_defines_existing_sources(self):
        config = check.load_css_report_config()
        assert config is not None, "site/check.yaml should define css_report"
        assert (generate.SITE / config["css"]).exists()
        assert (generate.SITE / config["js"]).exists()


class TestEndToEnd:
    def test_full_check_passes(self):
        """Run every blocking check (orphans, parity, staleness, presence,
        SEO, assets, HTML balance) against the real sources."""
        try:
            check.main()
        except SystemExit as e:  # main() exits 1 only when problems exist
            pytest.fail(f"check.main() failed (exit {e.code}): "
                        f"{check.PROBLEMS}")
        assert check.PROBLEMS == []
