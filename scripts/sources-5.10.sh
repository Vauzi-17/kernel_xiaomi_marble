#!/usr/bin/env bash
# Fetch the kernel, KernelSU-Next and clang pinned in sources-5.10.env.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/sources-5.10.env"
source "$root/scripts/mirrors.sh"
work=${WORK:-$root/work}
mkdir -p "$work"
linux="$work/linux"
ksu="$work/KernelSU-Next"

get_clang() {
  set -e
  [ ! -x "$work/clang/bin/clang" ] || return 0
  mkdir -p "$work/clang"
  curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors "$CLANG_URL" -o "$work/clang.tar.gz"
  tar -xzf "$work/clang.tar.gz" -C "$work/clang"
  rm "$work/clang.tar.gz"
  echo "clang ready: ${SECONDS}s"
}

get_linux() {
  set -e
  [ ! -d "$linux/.git" ] || return 0
  git init -q "$linux"
  git -C "$linux" fetch -q --depth=1 --no-tags "$KERNEL_REPO" "$KERNEL_COMMIT"
  git -C "$linux" checkout -q --detach FETCH_HEAD
  echo "kernel ready: ${SECONDS}s"
}

# The kernel repo links KernelSU-Next without a .gitmodules file, so clone it here.
# Full commit history is required: the KernelSU version is derived from its length.
get_ksu() {
  set -e
  [ ! -d "$ksu/.git" ] && [ ! -d "$linux/KernelSU-Next/.git" ] || return 0
  git clone -q --filter=blob:none --no-checkout "$KSU_REPO" "$ksu"
  git -C "$ksu" cat-file -e "$KSU_COMMIT" 2>/dev/null || git -C "$ksu" fetch -q origin "$KSU_COMMIT"
  git -C "$ksu" checkout -q -B dev-susfs "$KSU_COMMIT"
  echo "KernelSU-Next ready: ${SECONDS}s"
}

pids=()
for job in get_clang get_linux get_ksu; do
  "$job" &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "$pid"; done

if [ -d "$ksu/.git" ]; then
  rm -rf "$linux/KernelSU-Next"
  mv "$ksu" "$linux/KernelSU-Next"
fi
ksu="$linux/KernelSU-Next"

"$work/clang/bin/clang" --version | sed -n 1p | grep -F "($CLANG_BUILD" ||
  { echo "clang is not build $CLANG_BUILD" >&2; exit 1; }
test "$(git -C "$linux" rev-parse HEAD)" = "$KERNEL_COMMIT"
test "$(git -C "$linux" ls-tree HEAD KernelSU-Next | awk '{print $3}')" = "$KSU_COMMIT"
test "$(git -C "$ksu" rev-parse HEAD)" = "$KSU_COMMIT"
test -f "$linux/drivers/kernelsu/Kconfig"
base=$(git -C "$ksu" merge-base HEAD refs/remotes/origin/dev)
got=$((30000 + $(git -C "$ksu" rev-list --count "$base")))
echo "KernelSU-Next $got (phone: $KSU_VERSION)"
[ "$got" = "$KSU_VERSION" ] || echo "::warning::KernelSU version is $got, phone has $KSU_VERSION"
