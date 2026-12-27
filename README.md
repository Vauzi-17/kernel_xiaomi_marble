# Kernel marble (POCO F5 / Redmi Note 12 Turbo, SM7475)

Kernel pribadi untuk POCO F5 dengan ROM Lunaris Android 16. Dikerjakan bertahap dan di-build di GitHub Actions.

| Tahap | Isi | Status |
| --- | --- | --- |
| 1 | Build ulang 5.10.276 yang setara dengan kernel ROM | dikerjakan |
| 2 | Kernel 6.6 dan modulnya di-build | belum |
| 3 | Penyesuaian 6.6 dengan vendor Android 16 | belum |
| 4 | Boot pertama 6.6 tanpa menyentuh data | belum |

**Belum untuk dipasang.** Hasil Actions hanya `Image`, bukan zip siap flash, dan dicocokkan dengan satu ROM saja.

## Isi repo
- `sources-5.10.env`: commit kernel, KernelSU-Next, dan clang yang dikunci.
- `configs/marble-5.10.config`: isi `/proc/config.gz` dari ROM.
- `abi/vendor-modules-5.10.tsv`: simbol dan CRC yang diminta modul vendor ROM.
- `scripts/`: ambil sumber, build, dan pemeriksaan.

Build gagal kalau config berbeda dari ROM, atau kalau ada simbol yang membuat modul vendor ditolak kernel.

## Build
Actions > **Build 5.10** > Run workflow. Di Linux:

```sh
bash scripts/sources-5.10.sh
for s in config image modules collect; do bash scripts/build-5.10.sh $s; done
```

## Sumber
- Kernel: [marble-indonesia/kernel_xiaomi_sm8450](https://github.com/marble-indonesia/kernel_xiaomi_sm8450)
- Root: [KernelSU-Next](https://github.com/KernelSU-Next/KernelSU-Next)

Kernel Linux berlisensi GPL-2.0.
