"""Unit tests for the checker: tag balance, leaf collection, CSS tokens,
and an end-to-end run of every blocking check in memory."""
import pytest

import check
import generate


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


class TestLeafCollection:
    def test_groups_are_flattened_to_dotted_leaves(self):
        leaves = check.collect_leaves(generate.load_content())
        assert "meta.title" in leaves
        assert "faq.q1" in leaves
        assert "locale_switch.en_href" in leaves

    def test_generator_keys_are_excluded(self):
        leaves = check.collect_leaves(generate.load_content())
        for key in check.GENERATOR_KEYS:
            assert not any(leaf.startswith(key) for leaf in leaves)

    def test_every_collected_leaf_resolves(self):
        data = generate.load_content()
        for leaf in check.collect_leaves(data):
            assert generate.is_leaf(check.resolve(data, leaf))


class TestOrphans:
    def test_tag_into_generator_group_is_allowed(self):
        """{{ma_widgets.ni-hao}} and friends: tags that point directly into a
        generator group pass direction 1 by resolving, not by leaf membership."""
        data = generate.load_content()
        tags = set(check.collect_leaves(data)) | {"ma_widgets.ni-hao"}
        check.check_orphans(tags, data)
        assert check.PROBLEMS == []

    def test_tag_into_generator_group_must_resolve(self):
        data = generate.load_content()
        check.check_orphans({"ma_widgets.no-such-word"}, data)
        assert any("orphan tag" in p and "ma_widgets.no-such-word" in p
                   for p in check.PROBLEMS)


class TestCssTokens:
    def test_url_noise_is_not_a_class(self):
        tokens = check.css_class_tokens()
        assert "org" not in tokens
        assert "w3" not in tokens
        assert "woff2" not in tokens
        assert "hero__sticker--1" in tokens  # a real class is picked up

    def test_js_tokens_include_runtime_classes(self):
        tokens = check.js_class_tokens()
        assert {"is-open", "is-closed", "framer-text",
                "clone-item", "preparer__phone-frame-1"} <= tokens

    def test_orphan_css_is_clean_with_ignores(self):
        """Regression: current CSS/markup/JS pair must produce no warnings;
        a new orphan should fail this test and force an ignore-list decision."""
        data = generate.load_content()
        paths = generate.load_paths()
        template = generate.TEMPLATE_PATH.read_text(encoding="utf-8")
        outputs = {r["locale"]: generate.render(r["locale"], data,
                                                template, paths, r)
                   for r in paths["routes"]}
        check.check_orphan_css(outputs)
        assert check.WARNINGS == []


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
