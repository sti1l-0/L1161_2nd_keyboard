#!/usr/bin/env python3
"""Scan firmware for far-call (b1=0xE1, pi32v1-style 25-bit byte offset) and
4B branch (b1=0xEA) instructions targeting given VM address ranges."""
import struct, sys

FW = r'D:\User\Desktop\l1161\extracted\decrypted\app.bin'
BASE = 0x1E00120

def scan(ranges):
    d = open(FW, 'rb').read()
    n = len(d)
    hits = []
    for i in range(0, n - 4, 2):
        b0, b1 = d[i], d[i + 1]
        if b1 == 0xE1:
            iw2 = d[i + 2] | (d[i + 3] << 8)
            a1619 = iw2 & 0xF
            a2031 = iw2 >> 4
            off = (a1619 << 21) | (b0 << 13) | (a2031 << 1)
            for o in (off, off - (1 << 25)):
                tgt = i + 4 + o
                if inr(tgt, ranges):
                    hits.append((i, tgt, 'callV1 %02x e1 %02x %02x' % (b0, d[i+2], d[i+3])))
        if b1 == 0xEA:
            u = d[i + 2] | (d[i + 3] << 8)
            rel = s16(u) if (b0 & 0x40) else (u + 0x10000)
            tgt = i + 4 + rel * 2
            if inr(tgt, ranges):
                hits.append((i, tgt, 'br4 %02x ea %02x %02x' % (b0, d[i+2], d[i+3])))
    return hits

def s16(v):
    return v - 0x10000 if v & 0x8000 else v

def inr(tgt, ranges):
    for lo, hi in ranges:
        if lo <= tgt <= hi:
            return True
    return False

if __name__ == '__main__':
    ranges = [(BASE + 0x7060, BASE + 0x7100),
              (BASE + 0xab00, BASE + 0xac20)]
    hits = scan(ranges)
    print('total hits:', len(hits))
    for off, tgt, desc in hits:
        name = 'name_fn' if tgt < BASE + 0x7200 else 'map_fn'
        print(hex(off), '-> %s file %06x' % (name, tgt - BASE), desc)
