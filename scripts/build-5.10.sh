#!/usr/bin/env bash
# Pemakaian: build-5.10.sh config|image|modules|collect
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/sources-5.10.env"
work=${WORK:-$root/work}
out="$work/out"
dist="$work/dist"
export PATH="$work/clang/bin:$PATH"
export KBUILD_BUILD_USER=${KBUILD_BUILD_USER:-Vauzi-17} KBUILD_BUILD_HOST=${KBUILD_BUILD_HOST:-github}
cc=clang
command -v ccache >/dev/null && cc="ccache clang"
mk() { make -C "$work/linux" O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1 CC="$cc" -j"$(nproc)" "$@"; }

case "${1:?langkah}" in
config)
  mkdir -p "$out"
  cp "$root/configs/marble-5.10.config" "$out/.config"
  mk olddefconfig
  python3 "$root/scripts/check_config.py" "$root/configs/marble-5.10.config" "$out/.config"
  release=$(mk -s --no-print-directory kernelrelease | tail -1)
  echo "kernelrelease: $release"
  [ "$release" = "$KERNEL_RELEASE" ] || { echo "seharusnya $KERNEL_RELEASE" >&2; exit 1; }
  ;;
image) mk Image ;;
modules) mk modules ;;
collect)
  mkdir -p "$dist"
  cp "$out/arch/arm64/boot/Image" "$out/.config" "$out/System.map" "$out/Module.symvers" "$dist/"
  mv "$dist/.config" "$dist/kernel.config"
  grep -aoE 'Linux version 5[[:print:]]*' "$dist/Image" | sed -n 1p | tee "$dist/version.txt"
  python3 "$root/scripts/check_abi.py" "$root/abi/vendor-modules-5.10.tsv" "$dist/Module.symvers"
  (cd "$dist" && sha256sum Image kernel.config System.map Module.symvers version.txt > SHA256SUMS && cat SHA256SUMS)
  ;;
*) echo "langkah tidak dikenal: $1" >&2; exit 2 ;;
esac
