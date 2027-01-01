#!/usr/bin/env bash
# Build kernel 6.6, its vendor modules and the marble device tree on a hosted runner.
# Usage: build-6.6.sh sources|dt|kernel|modules|verify
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
set -a
source "$root/sources-6.6.env"
MARBLE_FRAGMENT="$root/configs/ksunext-6.6.config"
set +a
source "$root/scripts/mirrors.sh"
: "${RUNNER_TEMP:?}" "${VARIANT:?}"
port="$RUNNER_TEMP/porting"
tree="$RUNNER_TEMP/marble"
dt="$RUNNER_TEMP/devicetrees"
dtout="$RUNNER_TEMP/dt"
export CCACHE_BASEDIR="$tree"

fetch() {
  local dir=$1 url=$2 rev=$3
  git init -q "$dir"
  git -C "$dir" fetch -q --depth=1 --no-tags "$url" "$rev" ||
    { sleep 10; git -C "$dir" fetch -q --depth=1 --no-tags "$url" "$rev"; }
  git -C "$dir" checkout -q --detach "$rev"
  test "$(git -C "$dir" rev-parse HEAD)" = "$rev"
}

compile_dts() {
  local name=$1 out=$2 m="$tree/modules/qcom/opensource"
  clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I "$tree/src/include" -I "$tree/src/scripts/dtc/include-prefixes" -I "$dt/qcom" \
    -I "$m/audio-kernel/include" -I "$m/camera-kernel" -I "$m/synx-kernel" \
    "$dt/qcom/$name.dts" -o "$dtout/$name.pp"
  dtc -q -@ -I dts -O dtb -o "$dtout/$out" "$dtout/$name.pp"
}

case "${1:?step}" in
  sources)
    fetch "$port" "$PORTING_REPO" "$PORTING_COMMIT"
    # The DTBO is built from source here, not downloaded.
    git -C "$port" apply "$root/patches/porting/own-dtbo.patch"
    # Adds VARIANT=ksunext next to the porting repo's rootless and nova.
    git -C "$port" apply "$root/patches/porting/ksu-next.patch"
    git -C "$port" apply "$root/patches/porting/kernel-name.patch"
    # The porting scripts locate their own files through GITHUB_WORKSPACE.
    GITHUB_WORKSPACE="$port" bash "$port/ci/marble-sources.sh"
    for p in "$root"/patches/kernel/*.patch; do git -C "$tree/src" apply "$p"; done
    # Our own changes to the vendor modules, on top of the porting patches.
    for p in "$root"/patches/drivers/*.patch; do git -C "$tree/modules" apply "$p"; done
    ;;
  dt)
    fetch "$dt" "$DT_REPO" "$DT_COMMIT"
    # GPU levels, memory bus votes and the 130 Hz panel mode, as on the 5.10 kernel. Stock voltages.
    for p in "$root"/patches/devicetree/*.patch; do git -C "$dt" apply "$p"; done
    mkdir -p "$dtout"
    compile_dts ukee ukee.dtb
    compile_dts marble-sm7475-pm8008-overlay marble.dtbo
    fdtoverlay -i "$dtout/ukee.dtb" -o "$dtout/marble-merged.dtb" "$dtout/marble.dtbo"
    python3 -I "$root/scripts/dt_tool.py" pack "$dtout/marble.dtbo" "$RUNNER_TEMP/verified-dtbo.img"
    python3 -I "$root/scripts/dt_tool.py" check "$dtout/ukee.dtb" "$dtout/marble.dtbo"
    ;;
  kernel)
    clang --version
    python3 -u "$port/ci/marble-build.py" --kernel
    python3 -u "$port/ci/marble-verify.py" --cert-only
    ;;
  modules)
    python3 -u "$port/ci/marble-build.py" --external
    ;;
  verify)
    python3 -u "$port/ci/marble-verify.py"
    cp "$dtout"/{ukee.dtb,marble.dtbo,marble-merged.dtb} "$tree/artifacts/"
    # Exits non-zero whenever our own DTBO differs from its reference; kmi_report.py decides.
    (cd "$port" && python3 -B ci/marble_kmi.py "$tree/artifacts" --out "$RUNNER_TEMP/kmi.json") || true
    {
      python3 -I "$root/scripts/kmi_report.py" "$RUNNER_TEMP/kmi.json"
      python3 -I "$root/scripts/check_66.py" "$tree/artifacts"
    } | tee "$tree/artifacts/report.txt"
    (cd "$tree/artifacts" && sha256sum ukee.dtb marble.dtbo marble-merged.dtb report.txt | sed "s/  / /" >> SHA256SUMS)
    ;;
  *) echo "unknown step: $1" >&2; exit 2 ;;
esac
