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
| 7 | Android 16 on 6.18 | daily use on one phone since 2027-01-01, still experimental |

**Not ready to install.** Actions only produces a raw `Image`, modules and device tree, not a flashable zip, and everything is checked against a single ROM build on a single phone. The images are assembled by hand from the ROM's own.

## State of 6.18
Linux 6.18.39 with KernelSU-Next 33757, SUSFS 2.4.0 and ntsync, tested on a POCO F5 with 8 GB RAM and 256 GB storage and its existing encrypted `/data`. The 12 GB model and the Redmi Note 12 Turbo have not been tried.

**Works**
- Display at 60, 120 and 130 Hz, touch, GPU, hardware video, camera preview, sensors.
- Wi-Fi, LTE registration (the modem runs on copies of its partitions in RAM here), Bluetooth audio, speaker and the 3.5 mm jack.
- Deep sleep with Wi-Fi, modem and Bluetooth on. PPS fast charging.
- An unmodified OrangeFox recovery, including touch and reading `/data`.
- Heavy games through Winlator: Resident Evil 4 and Resident Evil 2 (both remakes, Direct3D 12) on Turnip. 3DMark Wild Life scores 8579 to 8600 with Adreno driver 863.1 and a small GPU undervolt that is not in this repository, about the same as on 5.10 (8541 to 8612).
- AnTuTu 12.0.5 finished with 1,594,283 points: CPU 577,574, GPU 352,368, memory 294,721, UX 369,620. That is one run at 60 Hz with Vulkan driver 891.17, all clocks held at their top and the vendor thermal service off. An older run on 5.10 (AnTuTu 12.0.4, other driver and settings) gave 1,580,546 with higher CPU and GPU scores, so the two are not a clean comparison.
- One idle night of 6.6 hours, airplane mode with Wi-Fi on: 94 % of the time asleep, 0.76 % battery per hour. The unused SD card driver (`sdhci_msm`) kept the phone awake for 5 seconds at every wake, so unload it on phones without a card slot.

**Not tested**
- Calls, SMS and mobile data.
- A GPS position. The receiver starts and sees satellites indoors, but had no fix yet.
- Reading an NFC tag. The chip answers and polls.
- USB OTG devices, the infrared blaster, the fingerprint reader and a screen lock.
- Battery drain over a night with the SIM on, headset microphones and buttons.

**Known problems**
- USB audio (DACs and USB-C headsets) probably has no sound: the Qualcomm offload driver is not ported.
- The UFS clocks stay at their top rate. Lowering them freezes the phone within seconds and the cause is unknown. `ufshcd_core.marble_skip` controls this, leave it at 2. It probably costs some battery.
- The GPU is preempted inside a draw only while no Turnip context is open. Turnip gives page faults with it, and the Qualcomm driver hangs without it. The Qualcomm driver inside Winlator is not covered by this and did hang.
- Allocation failure messages can appear when memory is almost full.

**Before you boot it:** without `marble_guard=` on the command line this kernel refuses every write to the internal storage. That is on purpose, for first boots. `marble_guard=use` is the mode for normal use. The phone here also starts with `msm_drm.marble_no_splash=1`, because the display sometimes hung at its first frame without it, and `ufs_qcom.marble_scaling=1`. Keep a backup and a kernel you can go back to: a wrong boot can lock `/data` for good.

## Layout
- `sources-5.10.env`, `sources-6.6.env`, `sources-6.18.env`: pinned source revisions.
- `configs/marble-5.10.config`: the ROM's `/proc/config.gz`.
- `configs/ksunext-6.6.config`: root and extra features for 6.6.
- `patches/devicetree/`: all 9 stock GPU levels (110 to 591 MHz), higher GPU memory bus votes, the 130 Hz panel mode and the panel size, with stock GPU voltages.
- `patches/6.18/`: fixes for the 6.18 port (storage, GPU, display, audio, Wi-Fi sleep, recovery) and the storage write guard.
- `patches/drivers/`: fixes for the 6.6 vendor modules, and an opt-in KGSL mode that gives large GPU buffers of one app their memory on first use (`lazy_uid`, off by default).
- `abi/vendor-modules-5.10.tsv`: symbols and CRCs required by the ROM's vendor modules.
- `mini/`: tiny init with a USB serial shell, for first boots without Android.
- `boot-6.6/`, `boot-6.18/`: module load order and blocklist, from the LineageOS sm8450-common device tree.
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
The builds fetch these from forks, see `scripts/mirrors.sh`, so they keep working if an original disappears.

- Kernel: [marble-indonesia/kernel_xiaomi_sm8450](https://github.com/marble-indonesia/kernel_xiaomi_sm8450)
- Kernel 6.6 patches and build scripts: [AMD178B/Marble-6.6-Porting](https://github.com/AMD178B/Marble-6.6-Porting) by ZeroArch
- Kernel 6.6, vendor modules and device tree: [tgiraud2007](https://github.com/tgiraud2007), based on [cupid-development](https://github.com/cupid-development)
- Kernel 6.18 port, module patches and device tree: [AMD178B/Marble-6.18-Porting](https://github.com/AMD178B/Marble-6.18-Porting)
- Root: [KernelSU-Next](https://github.com/KernelSU-Next/KernelSU-Next), SUSFS for 6.18 from [LingLuo17/susfs4ksu](https://github.com/LingLuo17/susfs4ksu)

The Linux kernel is licensed under GPL-2.0.
