#!/usr/bin/env python3
"""Capture to a blank SD card with stock Loader1, then cold-boot and play it."""

import argparse
from copy import copy
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from shutil import which
from struct import unpack_from
import subprocess
import sys
import tempfile
import time


def load(name):
    spec = spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stock = load('stock-boot')
ui = load('camera-ui')


def read_photo(card):
    """Read the first DCF photo from the FAT32 card made by make-sd-card.py."""
    with card.open('rb') as image:
        def read(offset, length):
            image.seek(offset)
            return image.read(length)

        volume = 512 * unpack_from('<I', read(0, 512), 0x1c6)[0]
        boot = read(volume, 512)
        sector, sectors_per_cluster, reserved, fats = unpack_from('<HBHB', boot, 11)
        table_sectors = unpack_from('<I', boot, 36)[0]
        cluster_bytes = sector * sectors_per_cluster
        fat = volume + sector * reserved
        data = fat + fats * table_sectors * sector

        def blocks(cluster):
            visited = set()
            while 2 <= cluster < 0x0ffffff8:
                if cluster in visited:
                    raise RuntimeError('Circular FAT chain')
                visited.add(cluster)
                yield read(data + (cluster - 2) * cluster_bytes, cluster_bytes)
                cluster = unpack_from('<I', read(fat + cluster * 4, 4))[0] & 0x0fffffff

        cluster = unpack_from('<I', boot, 44)[0]
        for name in (b'DCIM       ', b'100_PANA   ', b'P1000001JPG'):
            entry = next((block[i:i + 32] for block in blocks(cluster)
                          for i in range(0, len(block), 32) if block[i:i + 11] == name), None)
            if entry is None:
                return None
            cluster = unpack_from('<H', entry, 20)[0] << 16 | unpack_from('<H', entry, 26)[0]
        length = unpack_from('<I', entry, 28)[0]
        body = bytearray()
        for block in blocks(cluster):
            body.extend(block[:length - len(body)])
            if len(body) == length:
                break
        if len(body) != length or body[:2] != b'\xff\xd8':
            raise RuntimeError('The camera did not write a complete JPEG file')
        return body


def camera_ready(qmp, output, *, shooting=False):
    camera = ui.Camera(None, output, 35)
    camera.command = qmp
    if shooting:
        camera.tap('p', .15)
        camera.tap('1', .1)
    ui.complete_first_setup(camera, 150)
    camera.wait('Card services ready', lambda: camera.words(0x4150CD510, 1),
                lambda value: value == [5], seconds=90)
    return camera


def single_shot(qmp, output, delay):
    camera = camera_ready(qmp, output, shooting=True)
    time.sleep(3)

    def key(name, down):
        qmp('input-send-event', events=[{'type': 'key', 'data': {
            'key': {'type': 'qcode', 'data': name}, 'down': down}}])

    def shutter():
        return camera.words(0x416D240F0, 1)[0] & 3

    key('spc', True)
    camera.wait('Camera sampled half press', shutter, lambda value: value == 1)
    time.sleep(delay)
    key('f', True)
    camera.wait('Camera sampled full press', shutter, lambda value: value == 3)
    time.sleep(1.6)
    key('f', False)
    key('spc', False)
    time.sleep(7)


def playback_check(jpeg, decoder):
    reference = subprocess.check_output([decoder, '-strict', '-scale', '1/2', jpeg])
    magic, dims, depth, rgb = reference.split(b'\n', 3)
    if (magic, dims, depth, len(rgb)) != (b'P6', b'3000 2000', b'255', 18_000_000):
        raise RuntimeError('Expected an independently decoded 6000×4000 capture')
    samples = []
    for y in range(144, 496, 24):
        for x in range(70, 900, 45):
            i = (y * 2000 // ui.HEIGHT * 3000 + x * 3000 // ui.WIDTH) * 3
            samples.append((x, y, rgb[i:i + 3]))
    colors = [sum(expected) for _, _, expected in samples]
    if max(colors) - min(colors) < 30:
        raise RuntimeError('The capture lacks the contrast of the test scene')

    def check(qmp, output):
        camera = camera_ready(qmp, output)
        camera.tap('backspace', .075)
        camera.wait('Firmware entered playback', camera.osd,
                    lambda value: value[2] == 0x3001, seconds=90)

        def matches(frame):
            if ui.pixel(frame, 46, 25) != b'\x00\xb4\x00':
                return False
            count = sum(max(abs(a - b) for a, b in zip(ui.pixel(frame, x, y), expected)) <= 20
                        for x, y, expected in samples)
            if count * 10 >= len(samples) * 9:
                print(f'LCD matches the captured JPEG at {count}/{len(samples)} positions')
                return True
            return False

        camera.screen('captured-photo-playback', matches, seconds=90)

    return check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nand', type=Path, default=stock.ROOT / 'work/stock-fidelity/v37-loader1.raw')
    parser.add_argument('--loader1', type=Path, default=stock.ROOT / 'work/nand/plain/loader1.bin')
    parser.add_argument('--qemu', type=Path, default=stock.DEFAULT_QEMU)
    parser.add_argument('--djpeg', default=which('djpeg'))
    parser.add_argument('--observe', action='store_true', help='leave the verified playback window open')
    args = parser.parse_args()
    if not args.djpeg:
        parser.error('djpeg is required to check the new JPEG. See --djpeg.')

    args.loader1_control = args.loader1_ddr = args.test_scene = True
    args.require_handoff = args.menu = args.playback = False
    args.micon_sram = stock.ROOT / 'artifacts/ram/s5m2_sram_08400000.bin'
    args.micon_status = '000000'
    args.loader1_seconds = 20
    output_dir = stock.ROOT / 'work/stock-capture'
    output_dir.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix='run-', dir=output_dir))
    print(f'Evidence: {output}', flush=True)

    for attempt, half_press in enumerate((.85, 1.93, 1.31, .85, 1.93, 1.31), 1):
        evidence = output / f'capture-{attempt}'
        evidence.mkdir()
        capture = copy(args)
        capture.card = evidence / 'slot1.raw'
        capture.observe = False
        subprocess.run([sys.executable, stock.TOOLS / 'make-sd-card.py', capture.card], check=True)
        assert read_photo(capture.card) is None
        with tempfile.TemporaryDirectory(prefix='s5-capture-', dir='/tmp') as tmp:
            stock.verify_loader1(capture, Path(tmp), evidence,
                                 ui_check=lambda qmp, dest: single_shot(qmp, dest, half_press))
        photo = read_photo(capture.card)
        if photo:
            break
        print('No photo from this cold boot. Trying another shutter timing.', flush=True)
    else:
        raise RuntimeError('The original firmware did not save a photo in six attempts')

    jpeg = evidence / 'P1000001.JPG'
    jpeg.write_bytes(photo)
    print(f'DCIM/100_PANA/P1000001.JPG  {len(photo)} bytes  SHA-256 {sha256(photo).hexdigest()}',
          flush=True)
    playback = output / 'playback'
    playback.mkdir()
    args.card = capture.card
    args.test_scene = False
    args.require_handoff = args.playback = True
    with tempfile.TemporaryDirectory(prefix='s5-replay-', dir='/tmp') as tmp:
        stock.verify_loader1(args, Path(tmp), playback, ui_check=playback_check(jpeg, args.djpeg))


if __name__ == '__main__':
    main()
