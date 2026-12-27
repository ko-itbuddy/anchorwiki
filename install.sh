#!/bin/sh
# Installs AnchorWiki on macOS and Linux, for the user who runs it. Never with sudo.
#
#   curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh -s -- X.Y.Z
#
# It takes a published release (the latest one, or X.Y.Z), compares the SHA-256 of the archive with the file SHA256SUMS
# of the same release, and stops on any difference. That shows that the archive arrived whole and as it was published.
# It does not prove who published it: whoever can change the release can change both files.
#
# It writes the program to   ~/.local/share/anchorwiki/program   (below $ANCHORWIKI_HOME, when that is set)
# and the command to         ~/.local/bin/anc
# It changes no shell profile and installs no other program. AnchorWiki keeps its cache in ~/.cache/kag-harness, and uv
# its files in its usual folders, where it may fetch a Python. To take AnchorWiki out again: anc self uninstall
#
# `anc self update` runs this file too:  --latest prints the latest version, --unpack-only X.Y.Z leaves `anc` as it is.

# Everything is in functions, and the last line starts them: a download that was cut off does nothing.
releases=https://github.com/ko-itbuddy/anchorwiki/releases
protocol='=https' # for the redirects too

stop() {
  echo "AnchorWiki: $*" >&2
  exit 1
}

fetch() {
  curl -fsSL --proto "$protocol" --connect-timeout 20 --max-time 600 --max-filesize 200000000 "$@" </dev/null
}

is_version() {
  case $1 in (*[!0-9.]* | .* | *. | *..* | *.*.*.*) return 1 ;; (*.*.*) return 0 ;; (*) return 1 ;; esac
}

latest_version() {
  page=$(fetch -o /dev/null -w '%{url_effective}' "$releases/latest") || stop "the latest release could not be looked up. Nothing was changed."
  found=${page##*/tag/v}
  is_version "$found" || stop "no published release was found at $releases. Nothing was changed."
  echo "$found"
}

sha256_of() {
  if command -v sha256sum >/dev/null; then sum=$(sha256sum <"$1"); else sum=$(shasum -a 256 <"$1"); fi || return 1
  echo "${sum%% *}"
}

# Downloads, compares and unpacks into $work; only a program that starts is moved to $target.
unpack() {
  name=anchorwiki-$version
  for file in "$name.tar.gz" SHA256SUMS; do
    fetch -o "$work/$file" "$releases/download/v$version/$file" ||
      stop "$file of version $version could not be downloaded from $releases. Nothing was installed."
  done

  expected=$(awk -v name="$name.tar.gz" '$2 == name || $2 == "*" name { print $1 }' "$work/SHA256SUMS")
  actual=$(sha256_of "$work/$name.tar.gz") || stop "the SHA-256 could not be computed. Nothing was installed."
  [ "${#actual}" -eq 64 ] && [ "$actual" = "$expected" ] ||
    stop "the SHA-256 of $name.tar.gz is not the one in SHA256SUMS. Nothing was installed.
  expected: ${expected:-none}
  received: $actual"

  tar -tzf "$work/$name.tar.gz" >"$work/files" || stop "the archive cannot be read. Nothing was installed."
  if grep -v "^$name/" "$work/files" || grep -E '(^|/)\.\.(/|$)' "$work/files"; then
    stop "the archive holds the paths above, which lead out of its folder. Nothing was installed."
  fi
  if tar -tvzf "$work/$name.tar.gz" | grep '^[^-d]'; then
    stop "the archive holds the entries above, which are neither files nor folders. Nothing was installed."
  fi
  tar -xzof "$work/$name.tar.gz" -C "$work" || stop "the archive could not be unpacked. Nothing was installed."
  [ -f "$work/$name/scripts/self.py" ] || stop "version $version cannot be installed this way; the README of that version says how."
  (cd "$work/$name" && find . -type f | sed 's|^\./||') >"$work/shipped" || stop "$work cannot be read. Nothing was installed."
  mv "$work/shipped" "$work/$name/.shipped" # tells `anc self uninstall` what it may delete

  says=$(sh "$work/$name/scripts/anc" --version </dev/null) || stop "version $version does not start here. Nothing was installed."
  case $says in ("AnchorWiki $version "*) ;; (*) stop "the archive of $version calls itself: $says. Nothing was installed." ;; esac
  mkdir -p "$home/versions" || stop "$home cannot be written."
  mv "$work/$name" "$target" || stop "$target could not be written."
  echo "AnchorWiki $version: the SHA-256 is the published one. Unpacked to $target"
}

# Puts `anc` into ~/.local/bin. When it does not start from there, what was there before is put back.
switch() {
  command=$HOME/.local/bin/anc
  [ ! -f "$command" ] || cp -p "$command" "$work/before" || stop "$command could not be read."
  if sh "$target/scripts/anc" setup </dev/null; then
    says=$("$command" --version </dev/null) || says=
    # --version needs no environment. --help does: it prepares it, and says here why that cannot be done.
    case $says in ("AnchorWiki $version "*) "$command" --help </dev/null >/dev/null && return ;; esac
    if [ -f "$work/before" ]; then cp -p "$work/before" "$command"; else rm -f "$command"; fi
  fi
  [ -z "$new" ] || rm -rf "$target"
  stop "the command anc could not be set to $version; it is as it was before."
}

# shellcheck disable=SC2329 # called by the trap
clean_up() {
  [ -z "$work" ] || rm -rf "$work"
  rmdir "$home/versions" "$home" "${home%/*}" 2>/dev/null || : # only when they are empty
}

main() {
  set -u
  umask 022
  # An empty or relative entry of PATH leads into the open folder, which may be a stranger's.
  folders=; rest=$PATH:
  while [ "$rest" ]; do case $rest in (/*) folders=$folders:${rest%%:*};; esac; rest=${rest#*:}; done
  PATH=${folders#:}; [ "$PATH" ] || PATH=/usr/bin:/bin
  case ${HOME-} in (*:*) ;; (/*) for _d in "$HOME/.local/bin" "$HOME/.cargo/bin"; do if [ -d "$_d" ]; then case :$PATH: in (*:"$_d":*) ;; (*) PATH=$PATH:$_d ;; esac; fi; done ;; esac

  only=
  case ${1-} in (--latest) latest_version; exit ;; (--unpack-only) only=1; shift ;; esac
  version=${1-}
  [ -z "$version" ] || is_version "$version" || stop "'$version' is not a version such as 1.2.3. Nothing was changed."

  case $(uname -s) in (Darwin | Linux) ;; (*) stop "this script is for macOS and Linux. On Windows: git clone, see the README." ;; esac
  [ "$(id -u)" -ne 0 ] || [ -z "${SUDO_USER-}" ] || stop "run it without sudo: it installs for one user, into the home folder."
  case ${HOME-} in (/*) ;; (*) stop "HOME does not name a folder." ;; esac
  home=${ANCHORWIKI_HOME:-$HOME/.local/share/anchorwiki}/program
  case $home in (/*) ;; (*) stop "ANCHORWIKI_HOME has to be a full path." ;; esac

  missing=
  git --version >/dev/null 2>&1 || missing="$missing
  git   https://git-scm.com/downloads"
  uv --version >/dev/null 2>&1 || missing="$missing
  uv    https://docs.astral.sh/uv/getting-started/installation/   (it also fetches a Python when there is none)"
  [ -z "$missing" ] || stop "it needs these programs. Install them, then run the same line again:$missing"

  [ -n "$version" ] || version=$(latest_version) || exit 1
  target=$home/versions/$version
  work=
  trap clean_up EXIT
  trap 'exit 130' HUP INT TERM
  mkdir -p "$home" || stop "$home cannot be written."
  work=$(mktemp -d "$home/new.XXXXXX") || stop "$home cannot be written."

  new=
  [ -d "$target" ] || { unpack; new=1; }
  [ -z "$only" ] || exit 0
  switch
  [ -n "${ANCHORWIKI_SKIP_PLUGINS-}" ] || "$command" self plugins --yes </dev/null || :
  echo "AnchorWiki $version is installed.
  the program:       $target
  the command:       $command
  updates:           anc self update   (by itself: off; anc self auto on)
  plugins:           anc self plugins
  take it out again: anc self uninstall"
}

{ main "$@"; exit; }
