#!/usr/bin/env python3
"""PI32 decoder v3 — complete 16-bit table from kagaimiq.github.io/jielie/cpu/pi32.html
plus JieLi extensions confirmed empirically:
  - 6-byte rD = imm32:  bytes [0xC0|rd, 0xFF, imm32le]  (NOT in published table)
  - 4-byte 0xF3 family: bytes [xx, 0xF3, imm16le] — extended-ISA compare/alu-imm;
    in this firmware the imm16 values are BLE service UUIDs (0xFDxx/0xFExx)

Byte order (verified against clang output): b0=V[23:16], b1=V[31:24], b2=V[7:0], b3=V[15:8]
"""
import struct, sys

def s(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v

CONDS = ['eq','ne','cs','cc','mi','pl','vs','vc','hi','ls','ge','lt','gt','le','al','al']

def dec16(w):
    """Decode 16-bit instruction word. Returns text (offset-relative branches unresolved)."""
    v = w
    top4 = v >> 12
    # group0 special 12-bit decodes
    if v == 0: return 'nop'
    if v < 0x1000:
        tbl = {0x2:'bkpt',0x3:'hbkpt',0x4:'clrmacc',0x8:'csync',0x9:'ssync',0xA:'illeg',
               0xC:'lockset',0xE:'lockclr',0x10:'idle',0x20:'rts',0x30:'rti',0x38:'rte',
               0x40:'cli',0x60:'sti'}
        if v in tbl: return tbl[v]
        if 0x50 <= v <= 0x5F: return 'cli r%d' % (v & 0xF)
        if 0x70 <= v <= 0x7F: return 'sti r%d' % (v & 0xF)
        if 0x80 <= v <= 0xBF: return 'swi %d' % (v & 0x3F)
        if 0xC0 <= v <= 0xFF: return 'excpt %d' % (v & 0x3F)
        # rep / flush / goto reg / call reg / tbb / tbh : 0000000 1 A xxx...
        if (v >> 7) == 1 and (v >> 3) & 0xF in range(0, 8):
            sub = (v >> 3) & 0xF
            A = (v >> 6) & 1
            r = (A << 3) | (v & 7)
            names = {0:'flush',1:'flushinv',2:'iflush',3:'pfetch',4:'goto',5:'call',6:'tbb',7:'tbh'}
            if sub in names:
                return '%s r%d' % (names[sub], r) if sub < 6 else '%s [r%d]' % (names[sub], r)
            if sub == 8: return 'rep r%d, r%d' % (((v>>4)&0x3)+1, r)  # approx
        if (v >> 8) == 0x10: return 'rep %d, r%d' % ((v&0xF)+1, (v>>4)&0xF)
        if (v >> 12) == 0 and (v >> 8) == 0x1:  # 00001Aaaaaaaaaaa goto rel11
            return 'goto %+#x' % (s(v & 0x7FF, 11) * 2)
        if (v >> 8) in range(0x10, 0x1F):  # conditional short branches
            c = CONDS[(v >> 8) - 0x10]
            return 'j%s %+#x' % ('' if c=='al' else c, s(v & 0xFF, 8) * 2)
    # 001x: jz/jnz, lw pc-rel, ldm/stm
    if (v >> 12) == 1:
        if (v >> 11) == 2:  # 00100
            r = v & 7; off = s((v >> 3) & 0xFF, 8) * 2
            return '%s r%d, %+#x' % ('jz' if ((v>>10)&1)==0 else 'jnz', r, off)
        if (v >> 11) == 3:  # 00101 lw pc-rel
            return 'lw r%d, pc%+#x' % (v & 7, s((v >> 3) & 0x7F, 7) * 4)
        if (v >> 11) == 4: return 'lm {r0-r7&%02x}, [r%d++]' % (v & 0xFF, (v>>8)&7)
        if (v >> 11) == 5: return 'sm {r0-r7&%02x}, [r%d++]' % (v & 0xFF, (v>>8)&7)
    # 01000/01001/01010/01011 loads
    if (v >> 12) in (2, 3):
        g = v >> 12
        if g == 2 and (v >> 11) == 4:  # 01000 lw sp
            return 'lw r%d, sp%+#x' % (v & 7, s((v >> 3) & 0x7F, 7) * 4)
        if g == 2 and (v >> 11) == 5:  # 01001 lw [rY+imm]
            return 'lw r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x1F, 5) * 4)
        if g == 2 and (v >> 11) == 6:  # lhz
            return 'lhz r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x0F, 4) * 2)
        if g == 2 and (v >> 11) == 7:  # lbz
            return 'lbz r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x1F, 5))
        if g == 3 and (v >> 11) == 4: return 'sw r%d, sp%+#x' % (v & 7, s((v >> 3) & 0x7F, 7) * 4)
        if g == 3 and (v >> 11) == 5: return 'sw r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x1F, 5) * 4)
        if g == 3 and (v >> 11) == 6: return 'sh r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x0F, 4) * 2)
        if g == 3 and (v >> 11) == 7: return 'sb r%d, [r%d%+#x]' % (v & 7, (v >> 8) & 7, s((v >> 3) & 0x1F, 5))
    # 10000-10011: movs/add/add-sp/cmp imm8
    if (v >> 12) in (8, 9, 0xA, 0xB):
        g = v >> 12
        imm = s((v >> 3) & 0xFF, 8); r = v & 7
        if g == 8: return 'movs r%d, %d' % (r, imm)
        if g == 9: return 'add r%d, %d' % (r, imm)
        if g == 0xA: return 'add r%d, sp, %d' % (r, imm)
        if g == 0xB: return 'cmp r%d, %d' % (r, imm)
    # 101x shifts
    if (v >> 12) in (0xC, 0xD) and ((v >> 10) & 3) != 3:
        pass
    if (v >> 13) == 5:
        op = (v >> 10) & 3
        names = ['lsl','lsr','qasl','qasr']
        return '%s r%d, r%d, %d' % (names[op], v & 7, (v >> 8) & 7, (v >> 3) & 0x1F or 32)
    # 110x
    if (v >> 12) in (0xC, 0xD, 0xE):
        g = v >> 12
        rX = v & 0xF; rY = (v >> 4) & 0xF; rA = (v >> 7) & 1
        if v == 0xC000: return 'pop {r3-r0}'
        if 0xC000 <= v <= 0xC0FF and (v >> 8) in (0xC0, 0xC1):
            n = v & 0xF
            regs = 'r3-r0' if n==0 else ('pc' if (v>>4)==1 else '')
            return 'pop {...}'
        if (v >> 8) == 0xC2: return 'push {...}'
        if (v >> 8) == 0xC3: return 'testset b[r%d]' % (v & 0xF)
        if (v >> 8) in (0xC4, 0xC5): return 'pops/pushs sfr'
        if (v >> 8) == 0xC6: return 'mov r%d, r%d' % ((rA<<3)|(v&7), rY)
        if (v >> 8) == 0xC7: return 'mov sr%d, r%d' % ((rA<<3)|(v&7), rY)
        if (v >> 8) == 0xC8: return 'mov r%d, sr%d' % ((rA<<3)|(v&7), rY)
        if (v >> 7) == 0xC9: 
            names = ['uxtb','uxth','sxtb','sxth']
            return '%s r%d, r%d' % (names[v & 3], (v>>4)&7, (v>>0)&7)
        if (v >> 8) == 0xCA: return 'addrev r%d, r%d' % ((rA<<3)|(v&7), rY)
        if (v >> 8) == 0xCB: return 'add r%d, r%d' % ((rA<<3)|(v&7), rY)
        if (v >> 8) == 0xCC: return 'cmn r%d, r%d' % (rY, (rA<<3)|(v&7))
        if (v >> 8) == 0xCD: return 'add sp, %d' % s(v & 0xFF, 8)
        if (v >> 8) == 0xCE: return 'cmp r%d, r%d' % (rY, (rA<<3)|(v&7))
        if (v >> 6) == 0x33:
            names = ['lsl','lsr','qasl','qasr']
            return '%s r%d, r%d' % (names[v & 3], v & 7, (v >> 3) & 7)
        if (v >> 12) == 0xD:
            sub = (v >> 8) & 0xF
            imm = s((v >> 4) & 0xF, 4)
            if sub in (0,1,2,3):
                names = ['add','add','sub','sub']
                return 'r%d = r%d %s r%d' % (v&7, (v>>4)&7, '+' if sub in (0,1) else '-', (v>>8)&7)
        # bitops 11011
        if (v >> 8) in (0xD8, 0xD9, 0xDB):
            names = {0xD8:'bitset',0xD9:'bittgl',0xDB:'bitclr'}
            return '%s r%d, %d' % (names[v>>8], v & 7, (v >> 3) & 0x1F)
        if (v >> 7) == 0x1B5: return 'or r%d, r%d' % (v & 7, (v >> 3) & 7)
        # 11011100..: addc/subc/neg/rotr...
        if (v >> 7) in (0x1B8, 0x1B9, 0x1BA, 0x1B4):
            names = {0x1B8:'addc',0x1B9:'subc',0x1BA:'neg',0x1B4:'rotr'}
            return '%s r%d, r%d' % (names[v >> 7], v & 7, (v >> 3) & 7)
        if (v >> 6) == 0x376: return 'lslmacc %d' % ((v & 0x3F) or 64)
    return 'op%04x' % v

def dec4(b, off):
    """4-byte forms. b = 4 bytes. Returns (text, kind)."""
    v = b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24)
    w1 = b[0] | (b[1] << 8)   # first iword = V[31:16]
    w2 = b[2] | (b[3] << 8)   # second iword = V[15:0]
    # cmp imm12: 111011111000AaaaaaaaaaaaXxxx0000
    if (w1 & 0xFFF0) == 0xEF80:
        imm = s(((w1 & 0xF) << 8) | (b[2] & 0xFF), 12)
        r = (b[3] >> 4) & 0xF
        return 'cmp r%d, %d' % (r, imm), 'cmp12'
    # call rel24: 11100001AaaaaaaaaaaaaaaaaaaaBbbb
    if (w1 >> 8) == 0xE1:
        off24 = ((b[0] & 0xF) << 21) | (b[2] << 5) | ((b[3] >> 1) & 0xF) << 1 | ((b[3] & 1))
        # per spec: call s'BbbbAaaaaaaaaaaaaaaaaaaa0': V = 1110 0001 A(20bit) Bbbb
        # A = bits27-8, B = bits3-0
        A = (v >> 8) & 0xFFFFF; B = v & 0xF
        t = ((A << 1) | B)  # then sign-extend 25-bit
        t = s(t | ((t >> 24) and 0), 25)
        return 'call %+#x' % t, 'call24'
    # movz/movl/movh/movs: 11101010x/111010101x
    if (w1 >> 7) in (0x1D5, 0x1D6, 0x1D7) and False:
        pass
    if (b[1] & 0xFE) == 0xEA:
        sub = ((b[1] & 1) << 1) | ((b[0] >> 6) & 1)  # approx: page uses V[27:25]
        # V[27:24]=1110 1010|1 ; field: B=V[27], xxx=V[23:21]? page: 111010100B000Xxx...
        B = (b[1] >> 1) & 1  # V[27]
        g = (b[1] & 1)       # V[24] = 0 -> EAx family, 1 -> EA1x (movh/movs)
        # page: 111010100B000Xxx = movl ; 010 = movz ; 111010101B000 = movh ; 010 = movs
        mid = (b[0] >> 3) & 0x7  # V[23:21]
        r = ((b[0] >> 6) & 1) << 3 | (b[0] & 7)
        imm16 = b[2] | (b[3] << 8)
        if g == 0:
            name = {0:'movl', 2:'movz'}.get(mid, 'EA?%d' % mid)
        else:
            name = {0:'movh', 2:'movs'}.get(mid, 'EB?%d' % mid)
        imm = s(imm16, 16) if name == 'movs' else imm16
        return '%s r%d, %s' % (name, r, hex(imm)), 'mov16'
    # goto rel24: 11111010A...  -> b1 = 0xFA
    if b[1] == 0xFA:
        A = (b[0] & 0xF) | (b[2] << 4) | ((b[3] & 0xF) << 12)
        B = b[3] >> 4
        t = (A << 1) | B
        return 'goto24 %+#x' % s(t, 21), 'j24'
    # jcond rel24: 11111011 cond -> b1 = 0xFB
    if b[1] == 0xFB:
        cond = b[3] & 0xF
        A = (b[0] & 0xF) | (b[2] << 4) | ((b[3] >> 4) << 12)
        t = A << 1
        return 'j%s24 %+#x' % (CONDS[cond], s(t, 21)), 'jcc24'
    # 0xF3 family (extended): b1 == 0xF3
    if b[1] == 0xF3:
        imm16 = b[2] | (b[3] << 8)
        return 'OPF3 sub=%x r%d, 0x%04x' % ((b[0] >> 4) & 0xF, b[0] & 0xF, imm16), 'f3'
    return None, None

def walk(data, start, end):
    out = []
    i = start
    while i + 1 < end:
        b0, b1 = data[i], data[i+1]
        if b1 == 0xFF and 0xC0 <= b0 <= 0xCF and i + 6 <= end:
            imm = struct.unpack('<I', data[i+2:i+6])[0]
            if 0x01000000 <= imm <= 0x01FFFFFF or 0x1E000000 <= imm <= 0x1EFFFFFF or (imm != 0 and imm <= 0xFFFFF):
                out.append((i, 6, 'ld32', None))
                i += 6; continue
        if i + 4 <= end and b1 in (0xF3, 0xE1, 0xFA, 0xFB) or (i+4 <= end and (b0 | b1<<8) & 0xFFF0 == 0xEF80) or (i+4<=end and (b1 & 0xFE)==0xEA and (b1>>7)&1):
            pass
        if i + 4 <= end:
            txt, kind = dec4(data[i:i+4], i)
            if txt:
                out.append((i, 4, kind, txt))
                i += 4; continue
        w = b0 | (b1 << 8)
        out.append((i, 2, 'op16', dec16(w)))
        i += 2
    return out

def disasm(data, start, end, base):
    lines = []
    for off, ln, kind, txt in walk(data, start, end):
        b = data[off:off+ln]
        if kind == 'ld32':
            imm = struct.unpack('<I', b[2:6])[0]
            txt = 'r%d = 0x%08X' % (b[0] & 0xF, imm)
        lines.append('%06x: %-12s %s' % (off, b.hex(), txt))
    return '\n'.join(lines)

if __name__ == '__main__':
    data = open(sys.argv[1], 'rb').read()
    start = int(sys.argv[2], 16); end = int(sys.argv[3], 16)
    print(disasm(data, start, end, 0x1E00120))
