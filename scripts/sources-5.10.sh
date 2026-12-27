#!/usr/bin/env bash
# Ambil kernel, KernelSU-Next, dan clang sesuai sources-5.10.env.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/sources-5.10.env"
work=${WORK:-$root/work}
mkdir -p "$work"

if [ ! -x "$work/clang/bin/clang" ]; then
  mkdir -p "$work/clang"
  curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors "$CLANG_URL" -o "$work/clang.tar.gz"
  tar -xzf "$work/clang.tar.gz" -C "$work/clang"
  rm "$work/clang.tar.gz"
fi
"$work/clang/bin/clang" --version | sed -n 1p | grep -F "($CLANG_BUILD" ||
  { echo "clang bukan build $CLANG_BUILD" >&2; exit 1; }

if [ ! -d "$work/linux/.git" ]; then
  git init -q "$work/linux"
  git -C "$work/linux" fetch -q --depth=1 --no-tags "$KERNEL_REPO" "$KERNEL_COMMIT"
  git -C "$work/linux" checkout -q --detach FETCH_HEAD
fi
test "$(git -C "$work/linux" rev-parse HEAD)" = "$KERNEL_COMMIT"

# Repo kernel menunjuk KernelSU-Next tanpa .gitmodules, jadi di-clone sendiri.
# Riwayat commit wajib lengkap: nomor versi KernelSU dihitung dari jumlahnya.
ksu="$work/linux/KernelSU-Next"
if [ ! -d "$ksu/.git" ]; then
  rm -rf "$ksu"
  git clone -q --filter=blob:none --no-checkout "$KSU_REPO" "$ksu"
  git -C "$ksu" cat-file -e "$KSU_COMMIT" 2>/dev/null || git -C "$ksu" fetch -q origin "$KSU_COMMIT"
  git -C "$ksu" checkout -q -B dev-susfs "$KSU_COMMIT"
fi
test "$(git -C "$work/linux" ls-tree HEAD KernelSU-Next | awk '{print $3}')" = "$KSU_COMMIT"
test -f "$work/linux/drivers/kernelsu/Kconfig"
base=$(git -C "$ksu" merge-base HEAD refs/remotes/origin/dev)
got=$((30000 + $(git -C "$ksu" rev-list --count "$base")))
echo "KernelSU-Next $got (di HP: $KSU_VERSION)"
[ "$got" = "$KSU_VERSION" ] || echo "::warning::versi KernelSU $got, di HP $KSU_VERSION"
