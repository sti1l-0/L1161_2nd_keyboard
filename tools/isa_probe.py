#!/usr/bin/env python3
"""Enumerate pi32v2 compare/branch encodings via clang assembler roundtrip."""
import subprocess, os, tempfile, struct, sys

TOOL = r'D:\User\Desktop\l1161\release\pi32toolchain'

def enc(asm):
    """compile asm snippet, return .text bytes hex or error string"""
    with tempfile.TemporaryDirectory() as td:
        s = os.path.join(td, 't.s')
        o = os.path.join(td, 't.o')
        content = '.text\n.globl _s\n_s:\n  ' + asm + '\nL:\n'
        with open(s, 'w') as f:
            f.write(content)
        r = subprocess.run([os.path.join(TOOL, 'clang.exe'), '-target',
                            'pi32v2-unknown-unknown', '-c', s, '-o', o],
                           cwd=td, capture_output=True, text=True)
        if r.returncode != 0:
            return None
        d = open(o, 'rb').read()
        e_shoff = struct.unpack('<I', d[0x20:0x24])[0]
        e_shentsize = struct.unpack('<H', d[0x2e:0x30])[0]
        e_shnum = struct.unpack('<H', d[0x30:0x32])[0]
        e_shstrndx = struct.unpack('<H', d[0x32:0x34])[0]
        hdrs = []
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            name, typ, flags, addr, offset, size = struct.unpack('<IIIIII', d[off:off+24])
            hdrs.append((name, typ, offset, size))
        strtab_off = hdrs[e_shstrndx][2]
        for name, typ, offset, size in hdrs:
            nm = d[strtab_off+name:d.index(b'\x00', strtab_off+name)].decode(errors='replace')
            if nm == '.text' and size > 0:
                return ' '.join('%02x' % b for b in d[offset:offset+size])
        return None

if __name__ == '__main__':
    forms = []
    # cmp reg, imm8 for all regs, interesting imms
    for reg in range(16):
        for imm in (80, 32, -16, -48, -112, -32, 115, 4, 10, 24):
            forms.append('cmp r%d, %d' % (reg, imm))
    # register-register compares
    for ra in range(8):
        forms.append('cmp r%d, r0' % ra)
        forms.append('cmp r0, r%d' % ra)
    results = {}
    for f in forms:
        e = enc(f)
        if e:
            results.setdefault(e, []).append(f)
    print('=== 2/4-byte encodings produced ===')
    for e, fs in sorted(results.items()):
        print('%-12s <- %s' % (e, ', '.join(fs[:4])))
    print('=== failures ===')
    fails = [f for f in forms if enc(f) is None]
    print('failed forms (first 10):', fails[:10], ' total failed:', len(fails))
