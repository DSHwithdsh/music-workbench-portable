"""Reproduce the synthetic two-block download in an empty folder. No network."""
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import wave


def write_sample(root):
    root.mkdir(parents=True, exist_ok=False)
    name = '音阶 #1 & 100%.wav'
    rate = 44100
    block = rate // 2
    data = bytearray()
    for hz in (261.626, 329.628, 391.995, 523.251):
        for i in range(block):
            # Short fades avoid clicks at each note boundary.
            gain = min(1, i / 800, (block - i - 1) / 4000)
            value = round(2000 * gain * math.sin(2 * math.pi * hz * i / rate))
            data.extend(struct.pack('<hh', value, value))
    with wave.open(str(root / name), 'wb') as f:
        f.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        f.writeframes(data)
    content = (root / name).read_bytes()
    assert 262144 < len(content) < 524288
    row = {
        'title': '四个音符', 'artist': '合成测试', 'album': '传输样例',
        'format': 'WAV', 'bytes': len(content), 'sampleRate': rate, 'bitDepth': 16,
        'track': 1, 'disc': 1, 'object': name, 'allowExport': True,
        'sha256': hashlib.sha256(content).hexdigest()
    }
    (root / 'sample.json').write_text(
        json.dumps({'version': 1, 'items': [row]}, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    write_sample(Path(sys.argv[1]))
