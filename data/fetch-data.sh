#!/usr/bin/env bash
# Download the raw experiment archives from the data-v1/v3/v4/v5/v6/v7/v9/v10/v11/v12/v13/v14 releases, verify their sha256, and
# unpack them into the experiment directories. See data/MANIFEST.md.
#
# The data-v1 archives were built before the 2026-11 experiments/ reorganization, so their
# members still carry the old paths (e15/results/..., e16/results/...); dest_of/member_of map
# them. data-v3 already uses the new layout.
#   data/fetch-data.sh [name ...]     names: e15-metal e16-resident-inf e16-sbx e17-pycache baseline e17b e17c e17d e20 e21 e19 e22 e23 e24 (default: all)
set -euo pipefail

REPO="${MOCA_EXPERIMENTS_REPO:-rossoctl/moca-experiments}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# sha_of/tag_of <name>: the archive's sha256 and the release tag it is attached to.
# dest_of <name>: where the archive's tree goes; member_of <name>: its path inside the archive.
sha_of() {
  case "$1" in
    e15-metal) echo 99cfe2d0692600d264ea52d8c5e24c7bfdd4147b01dc02207bd50bb7f7b7dacb ;;
    e16-resident-inf) echo 01719466c3716608e9db65a2dff068dc7c9f6965ebbd336ab825283eae7eb311 ;;
    e16-sbx) echo 3fc449e171882cf1eabd43c0006226387b4c91ad3938c812f410c5dc2a35df81 ;;
    e17-pycache) echo 773b8391594b3c6bd63d7cd887422a7988c9aeea5b6c47da13face7b8da36329 ;;
    baseline) echo cb878d9d4eca74189b2efc44413b586bb69813980b16f7ceb32f3923db6c223e ;;
    e17b) echo c594c171edc54cf6382ac1c222eddac35566eac551c7654651d1eb797bcf7cba ;;
    e17c) echo ac540c22f1064adc3d133dd98bd69f36ac9fcc348f35820486101f94ec9dda3c ;;
    e17d) echo e671b38144663bc32336ae4ef36f63ad40c2d56065c55d8c7baea6a9ed8c4c82 ;;
    e20) echo c1bd309fd540a155ddd99fa504848ae1c86c9dd89aae7e30ad4702e123cb21eb ;;
    e21) echo 17ec0b521c1bb09601521bf6ef256e5c35daa3a8e7e6224cdcef2f621efc4d43 ;;
    e19) echo 9e2961a3242bdc11cd17613ea3ff7b21526f8cdd87eb703bcdd155a33e18424b ;;
    e22) echo 6b6d8aca6d1a50180b28634f5cdfcc2ae42fade8a4f5b6e8897636ac72b850f7 ;;
    e23) echo 293a579f488311748f1aee3d3b09c0f1a43591a40818857e3521498d9355fb46 ;;
    e24) echo a192ab16099fdb4a1fabc09b6d35602aaf5bbd571cc71f7690f40f7c8dd80da2 ;;
    *) return 1 ;;
  esac
}
tag_of() {
  case "$1" in
    e15-metal|e16-resident-inf|e16-sbx) echo data-v1 ;;
    e17-pycache) echo data-v3 ;;
    baseline) echo data-v4 ;;
    e17b) echo data-v5 ;;
    e17c) echo data-v6 ;;
    e17d) echo data-v7 ;;
    e20) echo data-v9 ;;
    e21) echo data-v10 ;;
    e19) echo data-v11 ;;
    e22) echo data-v12 ;;
    e23) echo data-v13 ;;
    e24) echo data-v14 ;;
    *) return 1 ;;
  esac
}
dest_of() {
  case "$1" in
    e15-metal) echo experiments/e15-session-density/results/metal ;;
    e16-resident-inf) echo experiments/e16-low-duty/results/resident-inf ;;
    e16-sbx) echo experiments/e16-low-duty/results/sbx ;;
    e17-pycache) echo experiments/e17-lease/results/raw/pycache ;;
    baseline|e17b|e17c|e17d|e20|e21|e19|e22|e23|e24) echo . ;;
    *) return 1 ;;
  esac
}
member_of() {
  case "$1" in
    e15-metal) echo e15/results/metal ;;
    e16-resident-inf) echo e16/results/resident-inf ;;
    e16-sbx) echo e16/results/sbx ;;
    e17-pycache) echo experiments/e17-lease/results/raw/pycache ;;
    baseline|e17b|e17c|e17d|e20|e21|e19|e22|e23|e24) echo . ;;
    *) return 1 ;;
  esac
}

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }

names=("$@")
[ ${#names[@]} -gt 0 ] || names=(e15-metal e16-resident-inf e16-sbx e17-pycache baseline e17b e17c e17d e20 e21 e19 e22 e23 e24)

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

for n in "${names[@]}"; do
  want="$(sha_of "$n")" || { echo "unknown archive: $n" >&2; exit 2; }
  tag="$(tag_of "$n")"
  f="moca-experiments-$n-raw.tar.gz"
  echo "fetching $f ($tag)"
  curl -fL --retry 3 -o "$tmp/$f" "https://github.com/$REPO/releases/download/$tag/$f"
  got="$(sha256 "$tmp/$f")"
  if [ "$got" != "$want" ]; then
    echo "checksum mismatch for $f: expected $want, got $got" >&2
    exit 1
  fi
  mkdir -p "$tmp/x"
  tar -xzf "$tmp/$f" -C "$tmp/x"
  dest="$(dest_of "$n")"; member="$(member_of "$n")"
  if [ "$member" = "." ]; then
    # members already carry full repo-relative paths (baseline, e17b, e17c, e17d, e20, e21, e19, e22, e23, e24)
    tar -xzf "$tmp/$f" -C "$ROOT"
    echo "extracted $n at the repo root"
  else
    mkdir -p "$ROOT/$dest"
    cp -R "$tmp/x/$member/." "$ROOT/$dest/"
    echo "extracted $n to $dest"
  fi
done
