set -eu
work=$(mktemp -d)
curl -fsSL --proto '=https' --retry 3 -o "$work/uv.tar.gz" https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz
echo "5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9  $work/uv.tar.gz" | sha256sum -c -
curl -fsSL --proto '=https' --retry 3 -o "$work/gungye-wiki.tar.gz" https://github.com/ko-itbuddy/gungye-wiki/releases/download/v@VERSION@/gungye-wiki-@VERSION@.tar.gz
echo "@SHA256@  $work/gungye-wiki.tar.gz" | sha256sum -c -
mkdir "$work/uv" "$work/gungye-wiki"
tar -xzf "$work/uv.tar.gz" -C "$work/uv" --strip-components=1
tar -xzf "$work/gungye-wiki.tar.gz" -C "$work/gungye-wiki" --strip-components=1
@LIGHT@GUNGYE_WIKI_BASE_REF="${gungye_wiki_base:-}" "$work/uv/uv" run --python 3.14 --project "$work/gungye-wiki" --frozen --no-dev --no-config "$work/gungye-wiki/scripts/check.py" --as-merged --kb "@KB@"@ADDED@
