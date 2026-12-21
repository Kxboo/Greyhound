"""Decode captured GPU texture payloads (raw mip-0 blocks) into exact pixels."""
import io
import struct

import numpy as np
from PIL import Image

BLOCK = {71: 8, 72: 8, 77: 16, 78: 16, 80: 8, 83: 16, 98: 16, 99: 16}
RAW = {56: ('<u2', 1), 42: ('<u4', 1), 62: ('u1', 1), 28: ('u1', 4), 29: ('u1', 4), 2: ('<f4', 4)}


def _dds(width, height, dxgi, payload):
    header = struct.pack('<4sI', b'DDS ', 124)
    header += struct.pack('<6I', 0x1007, height, width, 0, 0, 1) + b'\0' * 44
    header += struct.pack('<2I4s5I', 32, 4, b'DX10', 0, 0, 0, 0, 0)
    header += struct.pack('<5I', 0x1000, 0, 0, 0, 0)
    header += struct.pack('<5I', dxgi, 3, 0, 1, 0)
    return header + payload


def decode(path, width, height, dxgi):
    """Mip 0 as a numpy array: uint for integer formats, uint8 RGBA for block formats."""
    if str(path).lower().endswith('.png'):  # stand-ins and decoded overrides, already pixels
        image = Image.open(path).convert('RGBA')
        if image.size != (width, height):
            image = image.resize((width, height), Image.NEAREST)
        return np.asarray(image)
    data = open(path, 'rb').read()
    if dxgi in RAW:
        dtype, channels = RAW[dxgi]
        count = width * height * channels
        array = np.frombuffer(data, dtype, count=count)
        return array.reshape(height, width, channels) if channels > 1 else array.reshape(height, width)
    if dxgi not in BLOCK:
        raise ValueError(f'Unsupported texture format {dxgi}')
    size = max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * BLOCK[dxgi]
    # sRGB variants share their block encoding; the caller owns the colour space.
    plain = {72: 71, 78: 77, 99: 98}.get(dxgi, dxgi)
    image = Image.open(io.BytesIO(_dds(width, height, plain, data[:size])))
    image.load()
    return np.asarray(image.convert('RGBA'))
