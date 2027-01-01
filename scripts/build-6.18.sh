#!/usr/bin/env bash
# Build kernel 6.18, its vendor modules and the marble device tree on a hosted runner.
# Usage: build-6.18.sh prepare|tools|sources|config|kernel|modules|verify
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source "$root/sources-6.18.env"
source "$root/scripts/mirrors.sh"
: "${RUNNER_TEMP:?}"
port="$RUNNER_TEMP/porting"
tree="$RUNNER_TEMP/marble618"
out="$tree/out"
logs="$RUNNER_TEMP/logs"
dist="$RUNNER_TEMP/dist"
reference="$tree/diag-v3.25.config"
export PATH="$RUNNER_TEMP/pahole/bin:$HOME/.cargo/bin:/usr/lib/llvm-$LLVM_MAJOR/bin:$PATH"
export LIBCLANG_PATH="/usr/lib/llvm-$LLVM_MAJOR/lib"
export RUSTUP_TOOLCHAIN="$RUST_VERSION"
# No CCACHE_BASEDIR: it resolves symlinked sources such as qcom/waipio/pinctrl-waipio.c, which then
# pick up the wrong "pinctrl-msm.h". The runner paths never change, so it is not needed.
mkdir -p "$logs"

# run <log name> <command...>: keep the full output in a file, show only what matters.
run() {
  local log="$logs/$1.log" start=$SECONDS rc=0
  shift
  "$@" > "$log" 2>&1 || rc=$?
  echo "$(basename "$log" .log): exit $rc, $((SECONDS - start)) s, $(grep -c 'warning:' "$log" || true) warnings"
  if ((rc)); then
    grep -nE 'error:|Error [0-9]+|undefined!|No rule|fatal' "$log" | head -40 || true
    tail -60 "$log"
    return "$rc"
  fi
}

kmake() {
  make -C "$tree/common" O="$out" ARCH=arm64 LLVM=1 CC="ccache clang" -j"$(nproc)" "$@"
}

case "${1:?step}" in
  prepare)
    # Independent of each other, so run both at once and report every failure.
    bash "$0" tools & tools=$!
    bash "$0" sources & sources=$!
    rc=0
    wait "$tools" || rc=$?
    wait "$sources" || rc=$?
    exit "$rc"
    ;;
  tools)
    test "$(clang --version | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)" = "$LLVM_VERSION"
    run rustup rustup toolchain install "$RUST_VERSION" --profile minimal --component rust-src,rustfmt
    run bindgen cargo install --locked --version "$BINDGEN_VERSION" bindgen-cli
    git clone -q --depth 1 --branch "$PAHOLE_TAG" --recurse-submodules --shallow-submodules \
      "$PAHOLE_REPO" "$RUNNER_TEMP/dwarves"
    run pahole-config cmake -S "$RUNNER_TEMP/dwarves" -B "$RUNNER_TEMP/dwarves/build" \
      -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -D__LIB=lib -DCMAKE_INSTALL_PREFIX="$RUNNER_TEMP/pahole"
    run pahole cmake --build "$RUNNER_TEMP/dwarves/build" -j"$(nproc)" --target install
    clang --version | head -1
    rustc --version
    bindgen --version
    pahole --version
    ;;
  sources)
    git init -q "$port"
    git -C "$port" fetch -q --depth=1 --no-tags "$PORTING_REPO" "$PORTING_COMMIT"
    git -C "$port" checkout -q --detach FETCH_HEAD
    test "$(git -C "$port" rev-parse HEAD)" = "$PORTING_COMMIT"
    # Fetches the pinned upstreams, applies the patches and compares every tree hash.
    for try in 1 2 3; do
      if run "sources-$try" python3 -u "$port/prepare.py" "$tree"; then break; fi
      rm -rf "$tree"
      test "$try" != 3
      sleep 30
    done
    # The same fixes as on 6.6. The reference tree hashes are checked above, before these.
    for p in drivers/kgsl-gen7-ahb-cntl drivers/kgsl-lazy-memory drivers/sde-scaler-v2-old-hal; do
      (cd "$tree/modules" && git apply --verbose "$root/patches/$p.patch")
    done
    for p in display-keep-nomap-splash display-retry-stuck-reset display-close-boot-splash kgsl-start-worker-threads video-queue-wait-ops camera-region-buffer-ref audio-swr-register-size goodix-panel-id-early ipa-teardown-without-napi kgsl-preempt-level-auto; do
      (cd "$tree/modules" && git apply --verbose "$root/patches/6.18/$p.patch")
    done
    for p in devicetree/gpu-levels-ddr-boost devicetree/panel-size-mm devicetree/panel-130hz; do
      (cd "$tree/devicetrees" && git apply --verbose "$root/patches/$p.patch")
    done
    for p in ufs-keep-gdsc-on ufs-samsung-signal ufs-no-clock-scaling ufs-clock-request ufs-scaling-steps ufs-unipro-clock mtdoops-16mib smmu-flush-after-unmap marble-guard marble-guard-log marble-guard-keep marble-guard-use fscrypt-old-provisioning-key overlay-caller-creds adc-charger-scales adc-tm5-drop-val-int-check adc7-wait-for-eoc scm-64bit-dma qrtr-more-lookups qrtr-vendor-group qrtr-mhi-no-late-suspend cpufreq-walt-is-schedutil rpmh-fast-path-busy socinfo-vendor-files reboot-to-fastboot slimbus-remote-memory slimbus-satellite-protocol pm-sleep-test-module ffs-linear-by-default selinux-firmware-load-old-policy iommu-system-cache-flags iommu-mair-sign; do
      (cd "$tree/common" && git apply --verbose "$root/patches/6.18/$p.patch")
    done
    # KernelSU-Next, built in. Its Kbuild derives the version from the history and the branch name,
    # so this cannot be a shallow fetch.
    ksu="$tree/common/KernelSU-Next"
    git clone -q --filter=blob:none --no-checkout "$KSU_REPO" "$ksu"
    git -C "$ksu" cat-file -e "$KSU_COMMIT" 2>/dev/null || git -C "$ksu" fetch -q origin "$KSU_COMMIT"
    git -C "$ksu" checkout -q -B dev-susfs "$KSU_COMMIT"
    base=$(git -C "$ksu" merge-base HEAD refs/remotes/origin/dev)
    test $((30000 + $(git -C "$ksu" rev-list --count "$base"))) = "$KSU_VERSION"
    (cd "$ksu" && git apply --verbose "$root/patches/6.18/ksu-safe-mode-switch.patch")
    ln -s ../KernelSU-Next/kernel "$tree/common/drivers/kernelsu"
    echo 'obj-$(CONFIG_KSU) += kernelsu/' >> "$tree/common/drivers/Makefile"
    sed -i 's|^endmenu$|source "drivers/kernelsu/Kconfig"\n\n&|' "$tree/common/drivers/Kconfig"
    test "$(grep -c '^source "drivers/kernelsu/Kconfig"$' "$tree/common/drivers/Kconfig")" = 1
    # SUSFS hides the root from apps.
    git init -q "$RUNNER_TEMP/susfs"
    git -C "$RUNNER_TEMP/susfs" fetch -q --depth=1 --no-tags "$SUSFS_REPO" "$SUSFS_COMMIT"
    git -C "$RUNNER_TEMP/susfs" checkout -q --detach FETCH_HEAD
    test "$(git -C "$RUNNER_TEMP/susfs" rev-parse HEAD)" = "$SUSFS_COMMIT"
    cp "$RUNNER_TEMP/susfs/kernel_patches/fs/susfs.c" "$tree/common/fs/"
    cp "$RUNNER_TEMP/susfs/kernel_patches/include/linux/"susfs{,_def}.h "$tree/common/include/linux/"
    (cd "$tree/common" && git apply --verbose "$RUNNER_TEMP/susfs/kernel_patches/50_add_susfs_in_gki-android17-6.18.patch")
    grep -qx "#define SUSFS_VERSION \"$SUSFS_VERSION\"" "$tree/common/include/linux/susfs.h"
    clang -Wall -Wextra -Werror -I"$tree/common/block" "$root/scripts/guard_test.c" -o "$RUNNER_TEMP/guard_test"
    "$RUNNER_TEMP/guard_test" < /dev/null
    ! grep -q 'caps |= UFSHCD_CAP_AGGR_POWER_COLLAPSE' "$tree/common/drivers/ufs/host/ufs-qcom.c" || exit 1
    ! grep -q 'UFS_DEVICE_QUIRK_PA_TX_DEEMPHASIS_TUNING }' "$tree/common/drivers/ufs/host/ufs-qcom.c" || exit 1
    grep -q GEN7_CP_AHB_CNTL "$tree/modules/qcom/opensource/graphics-kernel/adreno_gen7.c"
    grep -q 'qcom,gpu-freq = <591000000>' "$tree/devicetrees/qcom/ukee.dtsi"
    ;;
  config)
    mkdir -p "$out"
    cp "$reference" "$out/.config"
    grep "^CONFIG_" "$root/configs/marble-6.18.config" >> "$out/.config"
    run config kmake olddefconfig
    python3 -I "$root/scripts/check_618.py" config "$reference" "$out/.config"
    # Every requested option has to survive olddefconfig.
    if grep "^CONFIG_" "$root/configs/marble-6.18.config" |
        sed -E 's/^(CONFIG_[A-Z0-9_]+)=n$/# \1 is not set/' | grep -vxFf "$out/.config"; then
      echo "the options above were not accepted"
      exit 1
    fi
    kmake -s kernelrelease
    ;;
  kernel)
    # One make call, so the drivers compile while vmlinux is being linked.
    # -k: report every broken driver in one run instead of one per run.
    run kernel kmake -k Image vmlinux modules marble/ukee.dtb \
      marble/marble-sm7475-pm8008-overlay.dtbo marble/marble-sm7475-pm8008-diag.dtbo
    ;;
  modules)
    # One group at a time: each one links against the symbols of the groups before it.
    # A failed group does not stop the others, so one run shows every problem.
    failed=()
    for index in $(python3 -I "$root/scripts/ext_618.py" "$tree" order); do
      mapfile -t args < <(python3 -I "$root/scripts/ext_618.py" "$tree" "$index")
      name="ext-$(printf %02d "$index")-$(basename "${args[0]}")"
      run "$name" kmake "${args[@]}" modules || failed+=("$name")
    done
    if ((${#failed[@]})); then
      echo "failed groups: ${failed[*]}"
      exit 1
    fi
    ;;
  verify)
    mkdir -p "$dist"
    cp "$out/arch/arm64/boot/Image" "$out/.config" "$out/System.map" "$dist/"
    cp "$out"/arch/arm64/boot/dts/marble/*.dtb* "$dist/"
    cp "$out/certs/signing_key.x509" "$dist/"
    # Never in the module partition, only loaded by hand for a test.
    llvm-strip --strip-debug "$out/kernel/power/marble_sleep_test.ko" -o "$dist/marble_sleep_test.ko"
    # Hidden from /proc/kallsyms, so only the ELF map can prove them.
    for name in ksu_handle_setresuid ksu_handle_sys_reboot susfs_init; do
      grep -qE " $name(\.llvm\.[0-9]+)?\$" "$dist/System.map" || { echo "missing root symbol: $name"; exit 1; }
    done
    python3 -I "$root/scripts/check_618.py" modules "$tree" "$dist" | tee "$dist/report.txt"
    ;;
  *) echo "unknown step: $1" >&2; exit 2 ;;
esac
