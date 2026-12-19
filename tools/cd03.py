#!/usr/bin/env python3
"""cd03 stream cipher reverse-engineered from L1161 upgrade tool (JL core 0x439c60)

Per disassembly:
  byte 0  : out = in ^ (state & 0xff)          # bl of the (32-bit) init value
  bytes 1+: state = cd03_step(state); out = in ^ new_hi(state)
cd03_step (16-bit state machine):
    bl = state & 0xff; bh = (state >> 8) & 0xff
    t  = bit7(bh) ^ 0x10
    new_lo = ((((t&1)<<3) ^ bh) << 1) | bit7(bl)
    new_hi = ((((t&1)<<4) ^ bl) << 1) | (t&1)
    state = (new_lo << 8) | new_hi
"""
def cd03_step(state: int) -> tuple:
    bl = state & 0xff
    bh = (state >> 8) & 0xff
    t = ((bh >> 7) & 1) ^ 0x10
    new_lo = (((((t & 1) << 3) ^ bh) << 1) | ((bl >> 7) & 1)) & 0xff
    new_hi = (((((t & 1) << 4) ^ bl) << 1) | (t & 1)) & 0xff
    return (new_lo << 8) | new_hi, new_hi

def cd03_encode(data: bytes, state: int) -> bytes:
    out = bytearray()
    if not data:
        return bytes(out)
    out.append(data[0] ^ (state & 0xff))
    st = state
    for b in data[1:]:
        st, ks = cd03_step(st)
        out.append(b ^ ks)
    return bytes(out)

def cd03_decode(data: bytes, state: int) -> bytes:
    return cd03_encode(data, state)

def byteArrayDataToKey(buf: bytes) -> int:
    """jl_key::byteArrayDataToKey - 16-bit cd03 state from 32-byte key block"""
    s = sum(buf[0:16]) & 0xff
    if s <= 0x10: cl = 0x55
    elif s >= 0xe0: cl = 0xaa
    else: cl = s
    esi = 0
    for k in range(4):
        pairs = [(buf[15-4*k] ^ buf[16+4*k], 4*k),
                 (buf[14-4*k] ^ buf[17+4*k], 4*k+1),
                 (buf[13-4*k] ^ buf[18+4*k], 4*k+2),
                 (buf[12-4*k] ^ buf[19+4*k], 4*k+3)]
        for x, bit in pairs:
            if x < cl:
                esi |= 1 << bit
    return esi

if __name__ == '__main__':
    import random
    for _ in range(100):
        d = bytes(random.randrange(256) for _ in range(50))
        s = random.randrange(0x10000)
        assert cd03_decode(cd03_encode(d, s), s) == d
    print('round-trip OK')
