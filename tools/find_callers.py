#!/usr/bin/env python3
"""Scan firmware for branch/call instructions targeting given VM address ranges.
Encodings empirically verified via clang pi32v2 roundtrip (2026-09-19):
  2B call:      [0x71, b1]                rel_words = b1 - 0xA0, target = pc_next + rel*2
  4B call/goto: [b0, 0xEA, rel16le]       rel_words = signed(iword2),  target = pc_next + rel*2
  6B cond-br:   [b0, 0xFF, imm16le, rel16le] rel_words = signed(iword2), target = pc_next + rel*2
"""
import struct, sys

FW = r'D:\User\Desktop\l1161\extracted\decrypted\app.bin'

def s16(v):
    return v - 0x10000 if v & 0x8000 else v

def scan(ranges):
    d = open(FW, 'rb').read()
    n = len(d)
    hits = []
    for i in range(0, n - 6, 2):
        b0, b1 = d[i], d[i + 1]
        pc_next = i + 2
        # 2-byte call
        if b0 == 0x71:
            rel = b1 - 0xA0
            tgt = pc_next + rel * 2
            if inr(tgt, ranges): hits.append((i, tgt, 'call2 %02x %02x' % (b0, b1)))
        # 4-byte call/goto family (b1 == 0xEA); b0 bit6 = signed-extend flag
        if b1 == 0xEA and i + 4 <= n:
            u = d[i + 2] | (d[i + 3] << 8)
            rel = s16(u) if (b0 & 0x40) else (u + 0x10000)
            tgt = pc_next + rel * 2
            if inr(tgt, ranges): hits.append((i, tgt, 'call4/goto4 %02x %02x %02x %02x' % (b0, b1, d[i+2], d[i+3])))
        # 6-byte conditional branch (b1 == 0xFF, but exclude ldimm32 C0-CF FF)
        if b1 == 0xFF and not (0xC0 <= b0 <= 0xCF) and i + 6 <= n:
            u = d[i + 4] | (d[i + 5] << 8)
            cands = [s16(u)] if (b0 & 0x40) else [s16(u), u + 0x10000]
            for rel in cands:
                tgt = pc_next + rel * 2
                if inr(tgt, ranges): hits.append((i, tgt, 'br6 %02x ff %02x%02x %02x%02x' % (b0, d[i+2], d[i+3], d[i+4], d[i+5])))
    return hits

def inr(tgt, ranges):
    for lo, hi in ranges:
        if lo <= tgt <= hi:
            return True
    return False

if __name__ == '__main__':
    # name function (0x7080..0x7100 region) and map dispatch (0xab5c..0xac10)
    ranges = [(0x1E00120 + 0x7080, 0x1E00120 + 0x7100),
              (0x1E00120 + 0xab5c, 0x1E00120 + 0xac10)]
    hits = scan(ranges)
    print('total hits:', len(hits))
    for off, tgt, desc in hits:
        name = 'name_fn' if tgt < 0x1E00120 + 0x7200 else 'map_fn'
        print(hex(off), '-> %s %06x' % (name, tgt - 0x1E00120), desc)
