#!/bin/sh
# Install the site pre-commit hook (idempotent).
# The flake dev-shell shellHook runs this every time the shell is entered,
# so it is safe (and expected) to run repeatedly: it writes the hook only
# when its content differs, and refuses to clobber a foreign hook.
set -eu

root="$(git rev-parse --show-toplevel 2>/dev/null)" || {
    echo "install-hooks: not inside a git repository" >&2
    exit 1
}
hook="$(git rev-parse --git-path hooks/pre-commit)"

tmp="$(mktemp)"
cat > "$tmp" <<'EOF'
#!/bin/sh
# mandarinassistant-site-check
# Installed by site/scripts/install-hooks.sh (flake dev-shell shellHook).
# When a commit stages site/ sources: run site/scripts/check.py (blocks on
# orphans, parity problems, stale site/public/ output, broken SEO tags,
# unbalanced HTML — fix with: python3 site/scripts/generate.py), then the
# site test suite (site/tests/) via pytest.
if git diff --cached --name-only | grep -q '^site/'; then
    if ! command -v python3 >/dev/null 2>&1; then
        echo "pre-commit: python3 not found; enter the dev shell first" >&2
        echo "(nix develop), or bypass with git commit --no-verify" >&2
        exit 1
    fi
    python3 site/scripts/check.py || exit 1
    if ! python3 -c 'import pytest' >/dev/null 2>&1; then
        echo "pre-commit: pytest not found; enter the dev shell (nix develop)" >&2
        exit 1
    fi
    exec python3 -m pytest site/tests -q
fi
EOF
chmod 755 "$tmp"

if [ -f "$hook" ]; then
    if cmp -s "$tmp" "$hook"; then
        rm -f "$tmp"
        exit 0  # already installed, nothing to do
    fi
    if ! grep -q "mandarinassistant-site-check" "$hook"; then
        echo "install-hooks: $hook exists and is not the site hook;" \
             "refusing to overwrite it" >&2
        rm -f "$tmp"
        exit 1
    fi
fi
mv "$tmp" "$hook"
echo "install-hooks: installed $hook"
