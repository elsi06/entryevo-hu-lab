> [!IMPORTANT]
> **This repository is archived.** Its code is included unchanged in [entryevo-shell-lab](https://github.com/elsi06/entryevo-shell-lab), which also adds the MINI F56 ECU experiments, a synthetic gateway, diagnostics and tests. Please use that repository instead.

# EntryEvo HU Lab

Build and boot the ARM32 base shell from an owner-supplied EntryEvo Sample Distro firmware file in an isolated QEMU guest. This project contains an extractor and boot helper, not BMW firmware or a ready-made system image. It does not provide the graphical iDrive interface, Android Auto, or the original ZGW firmware.

## Requirements

- Python 3.8 or newer.
- QEMU with `qemu-system-aarch64`.
- An uncompressed Linux ARM64 kernel for QEMU's `virt` machine, with ARM32 compatibility, initramfs/gzip support, and a PL011 console. The setup was tested with Ubuntu kernel `6.8.0-117-generic` on an Apple Silicon Mac.
- A local PSdZData copy that you have the right to use. The expected file is `swe/btld/btld_000034ac.bin.002_176_001` in the extracted data. A metadata-only package is insufficient. The extractor accepts only the verified SHA-256 value `20cb99177ea18a180368240453630937ef929587358b51a421217fb4a157b3cd`.

The firmware file remains at its original location. No firmware or generated image is included in this repository.

## Build and smoke test

Replace the example paths before running:

```sh
PSDZ="/path/to/psdzdata"
KERNEL="/path/to/uncompressed/arm64/Image"
python3 hu_lab.py build --firmware "$PSDZ/swe/btld/btld_000034ac.bin.002_176_001"
python3 hu_lab.py run --kernel "$KERNEL" --smoke
```

The build command creates `build/hu-rootfs.cpio.gz` locally. The smoke test boots QEMU without a network card, checks the original Bash and distribution marker, and prints `PASS` on success. Its serial log is written to `build/smoke.log`. If the SHA-256 check fails, verify the firmware version and that the BTLD file is complete. If boot fails, inspect the kernel architecture, ARM32 compatibility, and serial log.

For an interactive console:

```sh
python3 hu_lab.py run --kernel "$KERNEL"
```

Exit the shell to shut down the guest. Changes in the guest are held in RAM. The generated archive contains data from your firmware copy; keep it and the input file in your local workspace.

## Scope

The helper launches an isolated QEMU guest with `-nic none`; it does not connect to a vehicle. It supports research on software you are entitled to use. Do not upload firmware, generated root filesystems, credentials, or vehicle identifiers in issues or pull requests.

The original code and text in this repository are available under the [MIT License](LICENSE).
