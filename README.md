# marble kernel (POCO F5 / Redmi Note 12 Turbo, SM7475)

Personal kernel for the POCO F5 running Lunaris Android 16. Developed in stages and built with GitHub Actions.

| Stage | Goal | Status |
| --- | --- | --- |
| 1 | Rebuild 5.10.276 to match the ROM kernel | builds and boots (temporary boot test) |
| 2 | Build a 6.6 kernel, its modules and device tree | builds, not booted yet |
| 3 | Adapt 6.6 to the Android 16 vendor | not started |
| 4 | First 6.6 boot without touching user data | not started |

**Not ready to install.** Actions only produces a raw `Image`, not a flashable zip, and it is checked against a single ROM build.

## Layout
- `sources-5.10.env`, `sources-6.6.env`: pinned source revisions.
- `configs/marble-5.10.config`: the ROM's `/proc/config.gz`.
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
- Root: [KernelSU-Next](https://github.com/KernelSU-Next/KernelSU-Next)

The Linux kernel is licensed under GPL-2.0.
