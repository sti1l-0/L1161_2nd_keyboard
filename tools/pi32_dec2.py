#!/usr/bin/env python3
"""PI32 linear decoder v2 — with JieLi-confirmed instruction length rules.

Length rules (little-endian, word = b0 | b1<<8):
  6B: b1==0xFF and 0xC0<=b0<=0xCF  AND u32(b2..b5) looks like a plausible
      address/const (0x01Exxxxx flash, or small)  -> rD = imm32 (JieLi ext)
      else -> 4B macc (genuine DSP instr, e.g. 0xFFC5 style)
  4B: word & 0xFFF0 == 0xEF80                  -> cmp rF, imm12
      b1 == 0xE1                               -> call rel24 / cmp weirdimm
      b1 == 0xEA                               -> movz/movs/movl/movh imm16
      b1 == 0xFA                               -> j rel24
      b1 == 0xFB                               -> j<cond> rel20
      b1 == 0xE0 and group==7 patterns         -> 4B (treat 4B)
  2B: everything else
"""
import struct, sys, subprocess, os, tempfile

TOOL = r"D:\User\Desktop\l1161\release\pi32toolchain"

def plaus_imm32(u):
    # flash addr range used by this firmware (strings at 0x01E2xxxx) or general data
    return 0x01000000 <= u <= 0x0FFFFFFF or 0x1E000000 <= u <= 0x1EFFFFFF or (0x1E00000 <= u <= 0x1E40000)

def walk(data, start, end):
    """Return list of (offset, length, kind)."""
    out = []
    i = start
    while i + 1 < end:
        b0, b1 = data[i], data[i+1]
        w = b0 | (b1 << 8)
        if b1 == 0xFF and 0xC0 <= b0 <= 0xCF:
            if i + 6 <= end and plaus_imm32(struct.unpack('<I', data[i+2:i+6])[0]):
                out.append((i, 6, 'ldimm32'))
                i += 6
                continue
            out.append((i, 4, 'macc'))
            i += 4
            continue
        if (w & 0xFFF0) == 0xEF80:
            out.append((i, 4, 'cmp12')); i += 4; continue
        if b1 == 0xE1:
            out.append((i, 4, 'call24/cmpX')); i += 4; continue
        if b1 == 0xEA:
            out.append((i, 4, 'movimm16')); i += 4; continue
        if b1 == 0xFA:
            out.append((i, 4, 'j24')); i += 4; continue
        if b1 == 0xFB:
            out.append((i, 4, 'jcond20')); i += 4; continue
        if b1 == 0xE0:
            out.append((i, 4, 'grp7-4B')); i += 4; continue
        out.append((i, 2, 'op16'))
        i += 2
    return out

def decode_2b(w):
    """Best-effort decode of 2-byte ops using the slaspec knowledge."""
    g = (w >> 13) & 7
    if g == 0 and w == 0:
        return 'nop'
    if g == 0 and ((w >> 7) & 0x3F) == 3 and ((w >> 3) & 7) == 4:
        # j regAf
        return 'j r%d' % (((w >> 6) & 1) * 8 + (w & 7))
    if g == 0 and ((w >> 7) & 0x3F) == 3 and ((w >> 3) & 7) == 5:
        return 'call r%d' % (((w >> 6) & 1) * 8 + (w & 7))
    if g == 0 and ((w >> 12) & 1) == 1:
        cond = ['eq','ne','cs','cc','mi','pl','vs','vc','hi','ls','ge','lt','gt','le','','al'][(w >> 8) & 0xF]
        off = (w & 0xFF)
        if off >= 128: off -= 256
        return 'j%s %+#x' % (cond, off * 2)
    if g == 0 and ((w >> 11) & 1) == 1 and ((w >> 12) & 1) == 0:
        off = w & 0x7FF
        if off >= 1024: off -= 2048
        return 'j %+#x' % (off * 2)
    if g == 1 and ((w >> 11) & 0x3) == 0:
        kind = 'jz' if ((w >> 3) & 1) == 0 else 'jnz'
        off = (w >> 4) & 0x7F
        if off >= 64: off -= 128
        return '%s r%d, %+#x' % (kind, w & 7, off * 2)
    if g == 0 and ((w >> 8) & 0x1F) == 3:
        # if-else block
        cond = ['eq','ne','cs','cc','mi','pl','vs','vc','hi','ls','ge','lt','gt','le','','al'][(w >> 4) & 0xF]
        return 'if%s blk(%d,%d)' % (cond, (w >> 2) & 3, w & 3)
    return 'op%04x' % w

def disasm(data, start, end, base):
    lines = []
    for off, ln, kind in walk(data, start, end):
        b = data[off:off+ln]
        w = b[0] | (b[1] << 8)
        addr = base + off
        if kind == 'ldimm32':
            u = struct.unpack('<I', b[2:6])[0]
            txt = 'r%d = 0x%08X' % (b[0] & 0xF, u)
        elif kind == 'cmp12':
            imm = (b[0] & 0xF)
            if imm >= 8: imm -= 16
            imm = (imm << 8) | (b[2] & 0xFF)
            if imm >= 2048: imm -= 4096
            rF = (b[3] >> 4) & 0xF
            txt = 'cmp r%d, %d' % (rF, imm)
        elif kind == 'call24':
            txt = 'call24 %s' % b.hex()
        elif kind == 'movimm16':
            sub = b[0] & 0xF
            rlo = b[0] & 7; rhi = (b[0] >> 6) & 1
            r = rhi * 8 + rlo
            op = {2:'movz',3:'movs',0:'movl',1:'movh'}.get(((b[0]>>3)&7), '?')
            txt = '%s r%d, 0x%04x [%s]' % (op, r, struct.unpack('<H', b[2:4])[0], b.hex())
        elif kind == 'j24':
            txt = 'j24 [%s]' % b.hex()
        elif kind == 'jcond20':
            txt = 'jcond20 [%s]' % b.hex()
        elif kind == 'grp7-4B':
            txt = 'g7 [%s]' % b.hex()
        elif kind == 'macc':
            txt = 'macc [%s]' % b.hex()
        else:
            txt = decode_2b(w)
        lines.append('%06x: %-14s %s' % (off, b.hex(), txt))
    return '\n'.join(lines)

def objdump_verify(data, start, end):
    """Emit raw bytes as .s, assemble, run objdump -d; returns text."""
    seg = data[start:end]
    with tempfile.TemporaryDirectory() as td:
        s = os.path.join(td, 'v.s'); o = os.path.join(td, 'v.o')
        with open(s, 'w') as f:
            f.write('.section .text,\"ax\"\n_start:\n')
            for i in range(0, len(seg), 4):
                f.write('.byte ' + ', '.join('0x%02x' % x for x in seg[i:i+4]) + '\n')
        subprocess.run([os.path.join(TOOL,'clang.exe'),'-target','pi32-unknown-unknown','-c',s,'-o',o],
                       cwd=td, check=True, capture_output=True)
        r = subprocess.run([os.path.join(TOOL,'llvm-objdump.exe'),'-d',o], cwd=td, capture_output=True, text=True)
        return r.stdout

if __name__ == '__main__':
    data = open(sys.argv[1],'rb').read()
    start = int(sys.argv[2],16); end = int(sys.argv[3],16)
    base = int(sys.argv[4],16) if len(sys.argv)>4 else 0x1E00120
    print(disasm(data, start, end, base))
