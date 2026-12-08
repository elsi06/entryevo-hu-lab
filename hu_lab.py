#!/usr/bin/env python3
"""Build and boot the EntryEvo sample userspace from a local firmware copy."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
BUILD = HERE / 'build'
FIRMWARE_SHA256 = '20cb99177ea18a180368240453630937ef929587358b51a421217fb4a157b3cd'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build(firmware_path):
    # Write guest symlinks directly into cpio, never create them on the Mac.
    entries = {}
    firmware = firmware_path.read_bytes()
    if sha(firmware) != FIRMWARE_SHA256:
        raise ValueError('Expected btld_000034ac.bin.002_176_001 (SHA-256 mismatch).')
    for record in re.finditer(rb'/tmp/rootfs/([ -~]{1,240})\x00', firmware):
        offset = record.start() - 30
        if offset < 0 or firmware[offset:offset + 2] != b'\xb3\x06':
            continue
        name = record[1].decode()
        # Only the console programs, their runtime libraries and release banner.
        if not (name.startswith(('lib/', 'usr/lib/')) or name in
                {'bin', 'lib', 'usr', 'usr/lib', 'etc', 'etc/issue.net',
                 'bin/bash', 'bin/busybox.nosuid'}):
            continue
        if name.startswith('/') or '..' in PurePosixPath(name).parts or name in entries:
            raise ValueError(f'Invalid or duplicate guest path: {name}')
        mode = struct.unpack_from('<H', firmware, offset + 2)[0]
        if stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
            continue  # The guest mounts devtmpfs during early boot.
        path_end = record.end() - 1
        if stat.S_ISDIR(mode):
            entries[name] = (mode, b'', 0, 0)
            continue
        size = struct.unpack_from('<I', firmware, offset + 18)[0]
        if stat.S_ISLNK(mode):
            data = firmware[path_end + 1:path_end + 1 + size].rstrip(b'\0')
            if not data or b'\0' in data:
                raise ValueError(f'Invalid symlink: {name}')
        else:
            if not stat.S_ISREG(mode):
                raise ValueError(f'Unsupported APN file type: {name}')
            payload = memoryview(firmware)[path_end + 1:]
            # APN mixes verbatim payloads and individual zlib streams.
            if size and payload[0] == 0x78 and (payload[0] * 256 + payload[1]) % 31 == 0:
                data = zlib.decompress(payload)
            else:
                data = bytes(payload[:size])
            if len(data) != size:
                raise ValueError(f'APN payload length mismatch: {name}')
        entries[name] = (mode, data, 0, 0)

    for name in ('proc', 'sys', 'dev', 'dev/pts', 'run', 'tmp'):
        entries.setdefault(name, (stat.S_IFDIR | 0o755, b'', 0, 0))
    entries['tmp'] = (stat.S_IFDIR | 0o1777, b'', 0, 0)
    entries['dev/console'] = (stat.S_IFCHR | 0o600, b'', 5, 1)
    entries['dev/null'] = (stat.S_IFCHR | 0o666, b'', 1, 3)
    entries['init'] = (stat.S_IFREG | 0o755, (HERE / 'guest-init').read_bytes(), 0, 0)

    def resolve(name):
        seen = set()
        while stat.S_ISLNK(entries[name][0]):
            if name in seen:
                raise ValueError(f'Symlink loop: {name}')
            seen.add(name)
            target = entries[name][1].decode()
            import posixpath
            name = posixpath.normpath(posixpath.join('/' + posixpath.dirname(name), target)).lstrip('/')
        return name

    for required in ('bin/bash', 'bin/busybox.nosuid', 'lib/ld-linux-armhf.so.3', 'lib/libc.so.6'):
        data = entries[resolve(required)][1]
        if not (data.startswith(b'\x7fELF\x01\x01') and data[18:20] == b'\x28\x00'):
            raise ValueError(f'Not ARM32 little-endian ELF: {required}')

    output = io.BytesIO()
    ordered = sorted(entries, key=lambda n: (n.count('/'), n))
    for inode, name in enumerate(ordered + ['TRAILER!!!'], 1):
        mode, data, major, minor = entries.get(name, (0, b'', 0, 0))
        encoded = name.encode() + b'\0'
        fields = (inode, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1,
                  0, len(data), 0, 0, major, minor, len(encoded), 0)
        output.write(b'070701' + ''.join(f'{v:08x}' for v in fields).encode())
        output.write(encoded)
        output.write(b'\0' * (-output.tell() % 4))
        output.write(data)
        output.write(b'\0' * (-output.tell() % 4))
    compressed = gzip.compress(output.getvalue(), mtime=0)
    BUILD.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=BUILD, delete=False) as staged:
        staged.write(compressed)
    Path(staged.name).replace(BUILD / 'hu-rootfs.cpio.gz')
    print(f'Built {len(entries)} guest entries ({len(compressed)} compressed bytes).')


def run(args):
    kernel = args.kernel.resolve()
    initrd = BUILD / 'hu-rootfs.cpio.gz'
    if not kernel.is_file():
        raise ValueError('Kernel missing. Supply an ARM Linux kernel with --kernel PATH.')
    if not initrd.is_file():
        raise ValueError('Rootfs missing. Run build first.')
    image = kernel.read_bytes()
    arm64 = image[56:60] == b'ARM\x64'
    if not arm64 and image[36:40] != bytes.fromhex('18286f01'):
        raise ValueError('Expected an uncompressed ARM64 Image or an ARM32 zImage.')
    qemu_name = 'qemu-system-aarch64' if arm64 else 'qemu-system-arm'
    qemu = shutil.which(qemu_name)
    if not qemu:
        raise ValueError(f'{qemu_name} is not installed.')
    command = [qemu, '-machine', 'virt,highmem=off', '-cpu', 'cortex-a57' if arm64 else 'cortex-a15',
               '-accel', 'tcg', '-m', '512', '-smp', '2', '-nic', 'none',
               '-nographic', '-monitor', 'none', '-no-reboot',
               '-kernel', str(kernel), '-initrd', str(initrd),
               '-append', 'console=ttyAMA0,115200 rdinit=/init panic=0' +
               (' hu.smoke=1' if args.smoke else '')]
    if not args.smoke:
        return subprocess.call(command)
    log_path = BUILD / 'smoke.log'
    timed_out = False
    with log_path.open('wb') as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            code = process.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            code = process.returncode
    text = log_path.read_text(errors='replace')
    passed = (not timed_out and code == 0 and 'HU_BOOT_VERIFIED' in text
              and 'HU_SMOKE_EXIT=0' in text and 'Kernel panic' not in text)
    result = {'passed': passed, 'timed_out': timed_out, 'qemu_exit_code': code,
              'kernel_sha256': sha(kernel.read_bytes()),
              'initramfs_sha256': sha(initrd.read_bytes()), 'command': command}
    (BUILD / 'smoke-result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(text[-5000:])
    print(f'{"PASS" if passed else "FAIL"}: {log_path}')
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    rebuild = sub.add_parser('build')
    rebuild.add_argument('--firmware', type=Path, required=True)
    boot = sub.add_parser('run')
    boot.add_argument('--kernel', type=Path, required=True)
    boot.add_argument('--smoke', action='store_true')
    boot.add_argument('--timeout', type=int, default=120)
    args = parser.parse_args()
    try:
        if args.action == 'build':
            build(args.firmware)
        else:
            return run(args)
    except (OSError, ValueError, KeyError, StopIteration, zlib.error, subprocess.CalledProcessError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
