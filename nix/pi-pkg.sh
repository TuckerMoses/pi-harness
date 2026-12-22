# pi-pkg: add or remove a Pi package in the directory programs.pi-harness.packages.directory
# names, build it, then switch. It never writes Pi's settings, installs outside Nix or commits.
# Packaged by packages.nix (writeShellApplication adds the strict mode and PATH).

usage() {
  cat <<'EOF'
Usage: pi-pkg add NAME[@VERSION] [--yes] [--no-switch]
       pi-pkg remove NAME [--no-switch]
       pi-pkg list

Keeps one directory per Pi package in your Home Manager flake: a generated package.json with
one exact version, and the package-lock.json whose hashes pin it and its dependencies. Builds
them, then runs highwind-switch (home-manager switch if there is none). If a step fails, both
files are put back as they were. Nothing is committed: it ends by printing the command to run.

  add       Looks NAME up on the npm registry (the latest version unless you give one), shows
            what it is, asks, then builds and switches. For a package you already have, moves it
            to that version. Install scripts never run. Its extensions run as you, in Pi.
            Before switching, checks that Pi starts with your own extensions too.
  remove    Deletes the package's two files, and its directory if that leaves it empty, then
            switches.
  list      Prints the packages and their versions.

  --yes          Do not ask. Without a terminal, add never asks.
  --no-switch    Change the directory only; add still builds, to check the package.
  --flake DIR    The flake's checkout. Default: $HIGHWIND_FLAKE, else the path in
                 $XDG_CONFIG_HOME/highwind/flake.
  --config NAME  The configuration (default: <user>@<short hostname>).
EOF
}

say() { echo "pi-pkg: $*"; }
die() {
  echo "pi-pkg: $*" >&2
  exit 1
}

# ── Arguments ────────────────────────────────────────────────────────────────
cmd=${1:-}
case $cmd in
  add | remove | list) shift ;;
  -h | --help | help) usage; exit 0 ;;
  '') usage >&2; exit 1 ;;
  *) usage >&2; die "unknown command: $cmd" ;;
esac
flake="" config="" switch=1 yes=0
args=()
while (($#)); do
  case $1 in
    --flake) flake=${2:?--flake needs a directory}; shift 2 ;;
    --config) config=${2:?--config needs a name}; shift 2 ;;
    --no-switch) switch=0; shift ;;
    --yes | -y) yes=1; shift ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; die "unknown option: $1" ;;
    *) args+=("$1"); shift ;;
  esac
done
name="" version=""
if [[ $cmd == list ]]; then
  ((${#args[@]} == 0)) || die "list takes no arguments"
else
  ((${#args[@]} == 1)) || die "$cmd takes one package"
  name=${args[0]#npm:}
  if [[ $name == ?*@* ]]; then
    version=${name##*@}
    name=${name%@*}
  fi
  [[ $name =~ ^(@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*$ ]] \
    || die "'${args[0]}' is not an npm package name (git and local packages are not supported)"
  [[ -z $version || ($cmd == add && $version =~ ^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.+-]+)?$) ]] \
    || die "give an exact version like $name@1.2.3 with add, and none with remove"
fi

# ── Flake ────────────────────────────────────────────────────────────────────
flake_file=${XDG_CONFIG_HOME:-$HOME/.config}/highwind/flake
if [[ -z $flake && -n ${HIGHWIND_FLAKE:-} ]]; then
  flake=$HIGHWIND_FLAKE
elif [[ -z $flake && -s $flake_file ]]; then
  IFS= read -r flake < "$flake_file" || true
fi
[[ -n $flake ]] || die "no flake: give --flake DIR or set \$HIGHWIND_FLAKE"
[[ -e $flake/flake.nix ]] || die "no flake.nix in $flake"
flake=$(cd "$flake" && pwd -P)
command -v nix > /dev/null 2>&1 || PATH="$PATH:/nix/var/nix/profiles/default/bin:$HOME/.nix-profile/bin"
command -v nix > /dev/null 2>&1 || die "nix is not on PATH"
nixFlags=(--extra-experimental-features "nix-command flakes")
host=$(uname -n)
config=${config:-$(id -un)@${host%%.*}}
option="$flake#homeConfigurations.\"$config\".config.programs.pi-harness"

tmp=$(mktemp -d)
undo=0 keep=0
finish() {
  status=$?
  trap - EXIT
  trap '' INT TERM HUP
  if ((undo)); then restore; fi
  ((keep)) || rm -rf "$tmp"
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP

info=$(nix "${nixFlags[@]}" eval --json "$option" --apply 'c: {
  directory = if c.packages.directory == null then null else toString c.packages.directory;
  inherit (c.packages) managed;
}' 2> "$tmp/err") || die "could not evaluate homeConfigurations.\"$config\" in $flake: $(tail -5 "$tmp/err")"
store=$(jq -r '.directory // empty' <<< "$info")
[[ -n $store ]] || die "set programs.pi-harness.packages.directory in $config first"
# The flake is evaluated from a copy in the store; the same path under the checkout is ours.
root=$(git -C "$flake" rev-parse --show-toplevel 2> /dev/null || true)
tracked=${root:+1}
root=${root:-$flake}
[[ $store =~ ^/nix/store/[^/]+/(.+)$ ]] || die "programs.pi-harness.packages.directory ($store) is not inside $flake"
rel=${BASH_REMATCH[1]}

if [[ $cmd == list ]]; then
  for file in "$root/$rel"/*/package.json; do
    [[ -e $file ]] || continue
    jq -r '.dependencies | to_entries[] | "\(.key) \(.value)"' "$file"
  done
  exit 0
fi

rel=$rel/${name/\//+}
dir=$root/$rel
have=""
[[ ! -e $dir/package.json ]] || have=$(jq -r '.dependencies[]' "$dir/package.json")

# ── Undo ─────────────────────────────────────────────────────────────────────
# Two files, their index entries and the directories made for them are ours; never anything else
# in the package's directory, the checkout or the index. Armed until the last step is done.
files=(package.json package-lock.json)
paths=("$rel/package.json" "$rel/package-lock.json")
made=() unstaged=()
entries=""
index() { git -C "$root" ls-files -s -- "${paths[@]}"; }
begin() {
  local at=$dir file
  while [[ ! -e $at ]]; do
    made+=("$at")
    at=$(dirname "$at")
  done
  mkdir "$tmp/before"
  for file in "${files[@]}"; do
    if [[ -e $dir/$file || -L $dir/$file ]]; then cp -a "$dir/$file" "$tmp/before/"; fi
  done
  if [[ -n $tracked ]]; then
    entries=$(index)
    # Names git knows without content (add -N), which ls-files does not tell apart.
    git -C "$root" diff-files -z --name-only --diff-filter=A -- "${paths[@]}" > "$tmp/unstaged"
    mapfile -d '' -t unstaged < "$tmp/unstaged"
  fi
  undo=1
}
restore_index() {
  [[ $(index) != "$entries" ]] || return 0
  git -C "$root" update-index --force-remove -- "${paths[@]}" || return 1
  if [[ -n $entries ]]; then
    git -C "$root" update-index --index-info <<< "$entries" || return 1
  fi
  if ((${#unstaged[@]})); then
    git -C "$root" update-index --force-remove -- "${unstaged[@]}" || return 1
    git -C "$root" add -N -- "${unstaged[@]}" || return 1
  fi
}
restore() {
  local file ok=1
  for file in "${files[@]}"; do
    if [[ -e $tmp/before/$file || -L $tmp/before/$file ]]; then
      mkdir -p "$dir" || ok=0
      cp -a --remove-destination "$tmp/before/$file" "$dir/" || ok=0
    else
      rm -f "$dir/$file" || ok=0
    fi
  done
  if ((${#made[@]})); then rmdir "${made[@]}" 2> /dev/null || true; fi
  if ((!ok)); then
    keep=1
    echo "pi-pkg: could not put $rel back; the files it had are in $tmp/before" >&2
  fi
  if [[ -n $tracked ]] && ! restore_index; then
    ok=0
    echo "pi-pkg: could not put git's index back for $rel (is it locked?); see git -C $root status" >&2
  fi
  ((!ok)) || echo "pi-pkg: $rel is back as it was" >&2
}

# ── Add ──────────────────────────────────────────────────────────────────────
# npm gets an empty home and working directory: no login, no project files, no audit upload.
npm() {
  (cd "$tmp/npm" && env -u NODE_OPTIONS HOME="$tmp/npm" npm_config_userconfig="$tmp/npm/user" \
    npm_config_globalconfig="$tmp/npm/global" npm_config_cache="$tmp/cache" npm_config_ignore_scripts=true \
    npm_config_legacy_peer_deps=true npm_config_audit=false npm_config_fund=false \
    npm_config_update_notifier=false npm_config_registry="${PI_PKG_REGISTRY:-https://registry.npmjs.org/}" \
    npm "$@")
}

if [[ $cmd == add ]]; then
  # These come from Pi itself, whatever a package declares.
  host_re='@(earendil-works|mariozechner)/pi-(ai|agent-core|coding-agent|tui)|typebox'
  [[ ! $name =~ ^($host_re)$ ]] || die "$name is part of Pi, not a package for it"
  jq -e --arg n "$name" '.managed | index($n) == null' <<< "$info" > /dev/null \
    || die "$name would replace an extension the harness already manages"
  mkdir "$tmp/npm"
  if ! npm view "$name${version:+@$version}" name version time deprecated --json > "$tmp/view" 2> "$tmp/err"; then
    code=$(jq -r '.error.code // empty' "$tmp/view" 2> /dev/null || true)
    [[ $code != E404 ]] || die "npm has no package $name${version:+@$version}"
    die "npm could not look up $name: ${code:-} $(tail -5 "$tmp/err")"
  fi
  # npm prints nothing for a version that does not exist.
  [[ -s $tmp/view ]] || die "npm has no version $version of $name"
  version=$(jq -r .version "$tmp/view")
  [[ $have != "$version" ]] || die "$name $version is already installed"
  jq -n --arg n "$name" --arg v "$version" \
    '{name: "pi-package", version: $v, private: true, dependencies: {($n): $v}}' > "$tmp/npm/package.json"
  lock() { npm install --package-lock-only > /dev/null 2> "$tmp/err" || die "npm could not resolve $name: $(tail -5 "$tmp/err")"; }
  lock
  # Drop copies of Pi's own packages, then let npm drop what only they needed.
  jq --arg re "$host_re" '.packages |= (
    with_entries(select(.key | test("(^|/)node_modules/(" + $re + ")(/|$)") | not))
    | map_values(reduce ("dependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta") as $k (.;
        if .[$k] then .[$k] |= with_entries(select(.key | test("^(" + $re + ")$") | not)) else . end)))' \
    "$tmp/npm/package-lock.json" > "$tmp/lock"
  if ! jq -e --slurpfile a "$tmp/lock" '(.packages | keys) == ($a[0].packages | keys)' "$tmp/npm/package-lock.json" > /dev/null; then
    cp "$tmp/lock" "$tmp/npm/package-lock.json"
    lock
  fi
  unpinned=$(jq -r '[.packages | to_entries[] | select(.key != "" and .value.inBundle != true and
    (.value.integrity == null or .value.link == true)) | .key | sub(".*node_modules/"; "")] | join(", ")' "$tmp/npm/package-lock.json")
  [[ -z $unpinned ]] || die "$name needs packages npm gives no hash for ($unpinned), so they cannot be pinned"

  jq -r --arg n "$name" --arg v "$version" --arg have "$have" --slurpfile view "$tmp/view" '
    ([.packages | to_entries[] | select(.value.hasInstallScript == true) | .key | sub(".*node_modules/"; "")]) as $scripts
    | "\($n) \($v)" + (if $have != "" then " (now \($have))" else "" end),
      "  published     \($view[0].time[$v] // "unknown")",
      "  dependencies  \((.packages | length) - 2)",
      "  install scripts  \(if $scripts == [] then "none" else ($scripts | join(", ")) + " (never run)" end)",
      ($view[0].deprecated // empty | "  deprecated    \(.)")' "$tmp/npm/package-lock.json"
  if ((yes == 0)) && [[ -t 0 && -t 1 ]]; then
    read -r -p "Add it? Its code runs as you, with your files and logins. [y/N] " answer
    [[ $answer == [yY]* ]] || die "not added"
  fi

  begin
  mkdir -p "$dir"
  cp --remove-destination "$tmp/npm/package.json" "$tmp/npm/package-lock.json" "$dir/"
  # A flake sees only files git knows about; record the names, stage no content.
  if [[ -n $tracked ]]; then
    git -C "$root" add -N -- "${paths[@]}" || die "git cannot track $rel (is it ignored, or git's index locked?)"
  fi
  commit=("${paths[@]}")
else
  [[ -n $have ]] || die "$name is not installed; pi-pkg list shows what is"
  version=$have
  begin
  # Names never committed are forgotten, before anything else: a locked index stops it here.
  commit=() forget=()
  if [[ -n $tracked ]]; then
    for path in "${paths[@]}"; do
      if git -C "$root" cat-file -e "HEAD:$path" 2> /dev/null; then commit+=("$path"); else forget+=("$path"); fi
    done
  fi
  if ((${#forget[@]})); then
    git -C "$root" update-index --force-remove -- "${forget[@]}" || die "git cannot forget $rel (is its index locked?)"
  fi
  rm -f "$dir/package.json" "$dir/package-lock.json"
  rmdir "$dir" 2> /dev/null || say "kept $rel, which has other files"
fi

# ── Build and switch ─────────────────────────────────────────────────────────
# The build and the check name a package problem on lines of their own.
reason() { sed -n 's/^.*pi-pkg: //p' "$tmp/err" | awk '!seen[$0]++'; }
# Without a switch, remove does not build: that is the way out when several packages broke at once.
if [[ $cmd == add ]] || ((switch)); then say "building"; fi
if { [[ $cmd == add ]] || ((switch)); } && ! tree=$(nix "${nixFlags[@]}" build --no-link --print-out-paths "$option.packages.tree" 2> "$tmp/err"); then
  why=$(reason)
  die "${why:-the build failed: $(tail -20 "$tmp/err")}"
fi
if [[ $cmd == add ]]; then
  jq -r --arg n "$name" '.[$n] | (["extensions", "tools", "skills", "prompts", "themes"][] as $k
    | select(.[$k] | length > 0) | "  \($k): \(.[$k] | join(", "))"), (.warnings[] | "  warning: \(.)")' "$tree/resources.json"
  # The build cannot see extensions Home Manager does not link. Removing one never adds a clash.
  if ! TMPDIR=$tmp "$tree/check" "$HOME/.pi/agent" > /dev/null 2> "$tmp/err"; then
    why=$(reason)
    why=${why:-could not check your own extensions: $(tail -20 "$tmp/err")}
    if ((switch)); then
      die "$why
Nothing was switched. If this happens only because the check runs in an empty home, add it with
--no-switch and run the switch yourself."
    fi
    say "warning: $why"
  fi
fi
if ((switch)); then
  say "switching"
  if command -v highwind-switch > /dev/null 2>&1; then
    run=(highwind-switch --flake "$flake" --config "$config")
  elif command -v home-manager > /dev/null 2>&1; then
    run=(home-manager switch --flake "$flake#$config")
  else
    die "neither highwind-switch nor home-manager is on PATH"
  fi
  "${run[@]}" || die "${run[0]} failed, so the $cmd of $name is undone"
fi
undo=0

if [[ $cmd == add ]]; then say "added $name $version"; else say "removed $name $version"; fi
((switch)) || echo "Not switched; run highwind-switch to apply it."
if ((switch)); then echo "Open Pi sessions pick it up with /reload."; fi
# A package that was never committed leaves nothing to commit when it goes.
if [[ -z $tracked ]] || ((!${#commit[@]})); then exit 0; fi
echo "To keep it, review and commit:"
printf "git -C %q commit -m 'pi packages: %s %s %s' --" "$root" "$cmd" "$name" "$version"
printf ' %q' "${commit[@]}"
echo
