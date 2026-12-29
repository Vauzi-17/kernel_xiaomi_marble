# marble kernel (POCO F5 / Redmi Note 12 Turbo, SM7475)

Personal kernel for the POCO F5 running Lunaris Android 16. Developed in stages and built with GitHub Actions.

| Stage | Goal | Status |
| --- | --- | --- |
| 1 | Build 5.10.276 and 6.6 kernels, modules and device tree | done |
| 2 | Assemble boot images from the ROM's own | done |
| 3 | Rollback drill and persistent kernel logs | done |
| 4 | First 6.6 boot with a mini ramdisk, no Android and no user data | done: CPUs, storage, USB and panel detection work |
| 5 | Android 16 on 6.6 | works with the real encrypted `/data`: Wi-Fi, LTE, sensors, camera |
| 6 | Root and extras on 6.6 | the same KernelSU-Next and SUSFS as on 5.10 and ntsync work; testing the GPU memory boost, 130 Hz and charge limit |

The `6.18` branch adds an experimental 6.18 build next to these. It has not booted on a phone yet.

**Not ready to install.** Actions only produces a raw `Image`, not a flashable zip, and it is checked against a single ROM build.

## Layout
- `sources-5.10.env`, `sources-6.6.env`, `sources-6.18.env`: pinned source revisions.
- `configs/marble-5.10.config`: the ROM's `/proc/config.gz`.
- `configs/ksunext-6.6.config`: root and extra features for 6.6.
- `patches/devicetree/`: all 9 stock GPU levels (110 to 591 MHz), higher GPU memory bus votes and the 130 Hz panel mode for 6.6, with stock GPU voltages.
- `patches/drivers/`: fixes for the 6.6 vendor modules, and an opt-in KGSL mode that gives large GPU buffers of one app their memory on first use (`lazy_uid`, off by default).
- `abi/vendor-modules-5.10.tsv`: symbols and CRCs required by the ROM's vendor modules.
- `mini/`: tiny init with a USB serial shell, for first boots without Android.
- `boot-6.6/`: module load order and blocklist, from the LineageOS sm8450-common device tree.
- `scripts/`: source fetching, building, checks, and image assembly (`vboot_tool.py`).

The build fails if the config differs from the ROM, or if any symbol would make the kernel reject a vendor module.

## Building
Go to Actions > **Build 5.10** > Run workflow, or on Linux:

```sh
bash scripts/sources-5.10.sh
for s in config image modules collect; do bash scripts/build-5.10.sh $s; done
```

## Commit messages
[Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `ci:`, `docs:`, `refactor:`, `chore:`.

## Sources
- Kernel: [marble-indonesia/kernel_xiaomi_sm8450](https://github.com/marble-indonesia/kernel_xiaomi_sm8450)
- Kernel 6.6 patches and build scripts: [AMD178B/Marble-6.6-Porting](https://github.com/AMD178B/Marble-6.6-Porting) by ZeroArch
- Kernel 6.6, vendor modules and device tree: [tgiraud2007](https://github.com/tgiraud2007), based on [cupid-development](https://github.com/cupid-development)
- Kernel 6.18 port, module patches and device tree: [AMD178B/Marble-6.18-Porting](https://github.com/AMD178B/Marble-6.18-Porting)
- Root: [KernelSU-Next](https://github.com/KernelSU-Next/KernelSU-Next)

The Linux kernel is licensed under GPL-2.0.
