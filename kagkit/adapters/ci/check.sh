set -eu
work=$(mktemp -d)
curl -fsSL --proto '=https' --retry 3 -o "$work/uv.tar.gz" https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz
echo "5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9  $work/uv.tar.gz" | sha256sum -c -
curl -fsSL --proto '=https' --retry 3 -o "$work/anchorwiki.tar.gz" https://github.com/ko-itbuddy/anchorwiki/releases/download/v@VERSION@/anchorwiki-@VERSION@.tar.gz
echo "@SHA256@  $work/anchorwiki.tar.gz" | sha256sum -c -
mkdir "$work/uv" "$work/anchorwiki"
tar -xzf "$work/uv.tar.gz" -C "$work/uv" --strip-components=1
tar -xzf "$work/anchorwiki.tar.gz" -C "$work/anchorwiki" --strip-components=1
@LIGHT@ANCHORWIKI_BASE_REF="${anchorwiki_base:-}" "$work/uv/uv" run --python 3.14 --project "$work/anchorwiki" --frozen --no-dev --no-config "$work/anchorwiki/scripts/check.py" --as-merged --kb "@KB@"@ADDED@
