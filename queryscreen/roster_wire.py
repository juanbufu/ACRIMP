"""Net roster patch. Both versions/roots must be bound by the outer protocol."""
import struct
from bisect import bisect_left

MODES = ('raw', 'fixed', 'bitmap', 'rank')
HEADER = struct.Struct('>BII')


def address_bytes(text):
    value = bytes.fromhex(text.removeprefix('0x'))
    if len(value) != 20 or text != '0x' + value.hex():
        raise ValueError('not a canonical address')
    return value


def encode_patch(old_set, new_set, mode):
    added, removed = sorted(new_set - old_set), sorted(old_set - new_set)
    out = bytearray(HEADER.pack(MODES.index(mode), len(added), len(removed)))
    for a in added:
        out.extend(address_bytes(a))
    if mode == 'raw':
        for a in removed:
            out.extend(address_bytes(a))
        return bytes(out)
    old = sorted(old_set) if removed else ()
    width = max(1, ((len(old_set) - 1).bit_length() + 7) // 8)
    bitmap = bytearray((len(old_set) + 7) // 8) if mode == 'bitmap' else b''
    previous = -1
    for a in removed:
        index = bisect_left(old, a)
        if mode == 'fixed':
            out.extend(index.to_bytes(width, 'big'))
        elif mode == 'bitmap':
            bitmap[index // 8] |= 1 << (index % 8)
        else:
            gap = index - previous - 1
            while gap >= 128:
                out.append(128 | (gap & 127)); gap >>= 7
            out.append(gap)
            previous = index
    out.extend(bitmap)
    return bytes(out)


def apply_patch(old_set, wire):
    if len(wire) < HEADER.size:
        raise ValueError('truncated header')
    mode, na, nr = HEADER.unpack_from(wire)
    cut = HEADER.size + 20 * na
    if mode >= len(MODES) or cut > len(wire) or nr > len(old_set):
        raise ValueError('invalid patch header')
    added = {'0x' + wire[i:i+20].hex() for i in range(HEADER.size, cut, 20)}
    data = wire[cut:]
    if mode == 0:
        if len(data) != 20 * nr:
            raise ValueError('bad address payload')
        removed = {'0x' + data[i:i+20].hex() for i in range(0, len(data), 20)}
    else:
        if mode == 1:
            width = max(1, ((len(old_set) - 1).bit_length() + 7) // 8)
            if len(data) != width * nr:
                raise ValueError('bad fixed payload')
            indices = [int.from_bytes(data[i:i+width], 'big') for i in range(0, len(data), width)]
        elif mode == 2:
            if len(data) != (len(old_set) + 7) // 8:
                raise ValueError('bad bitmap length')
            indices = [8*i+j for i, octet in enumerate(data) if octet for j in range(8) if octet & (1 << j)]
        else:
            indices, pos, last = [], 0, -1
            for _ in range(nr):
                gap = shift = 0
                while True:
                    if pos >= len(data) or shift > 28:
                        raise ValueError('bad rank gap')
                    octet = data[pos]; pos += 1
                    gap |= (octet & 127) << shift
                    if octet < 128:
                        if shift and not octet:
                            raise ValueError('overlong rank gap')
                        break
                    shift += 7
                last += gap + 1
                indices.append(last)
            if pos != len(data):
                raise ValueError('surplus rank payload')
        if len(indices) != nr or any(i >= len(old_set) for i in indices):
            raise ValueError('rank outside roster')
        old = sorted(old_set) if nr else ()
        removed = {old[i] for i in indices}
    if len(added) != na or len(removed) != nr or added & old_set or not removed <= old_set:
        raise ValueError('invalid changes for this base')
    return (old_set - removed) | added
