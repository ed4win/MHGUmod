import sys, struct, zlib, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_tool import parse, body

# ARC 头部：magic(4) + version(u16) + count(u16) + u32
# 条目 0x50：name[0x40] + hash u32 + csize u32 + dsize u32 + offset u32
# dsize 最高位 0x40000000 = 内容用 zlib 压缩，低 30 位是解压后长度
FLAG = 0x40000000
DATA_START = 0x10000
ALIGN = 0x10


def rebuild(src, out, replacements=None):
    replacements = replacements or {}
    d, ver, es = parse(src)
    rows, blobs, cur = [], [], DATA_START
    table_end = 0x0C + len(es) * 0x50
    data_start = max(DATA_START, (table_end + 0xFFF) & ~0xFFF)
    cur = data_start
    for e in es:
        name = e[0]
        name_off, h, csize, dsize, off = e
        b = replacements.get(name)
        if b is not None:
            # 有替换内容：统一按 zlib 压缩存储
            c = zlib.compress(b, 9)
            ds = FLAG | len(b)
        elif (dsize & 0xC0000000) == FLAG:
            raw = body(d, e)[0]
            c = zlib.compress(raw, 9)
            ds = FLAG | len(raw)
        else:
            # 原条目未压缩（标志位 0）：原样搬运存储字节，避免改变它的存储格式
            c = d[off:off + csize]
            ds = dsize
        rows.append((name, h, len(c), ds, cur))
        blobs.append((cur, c))
        cur = (cur + len(c) + ALIGN - 1) & ~(ALIGN - 1)

    buf = bytearray(cur)
    buf[0:0x0C] = d[0:0x0C]
    struct.pack_into('<H', buf, 6, len(es))
    p = 0x0C
    for name, h, cs, ds, off in rows:
        nb = name.encode('ascii')
        if len(nb) > 0x40:
            raise SystemExit(f'name too long: {name}')
        buf[p:p + len(nb)] = nb
        struct.pack_into('<4I', buf, p + 0x40, h, cs, ds, off)
        p += 0x50
    for off, c in blobs:
        buf[off:off + len(c)] = c

    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    with open(out, 'wb') as f:
        f.write(buf)
    return len(rows), len(buf)


def verify(src, out, replacements=None):
    """重建后必须能解析回去，且每个条目内容与期望一致。"""
    replacements = replacements or {}
    da, _, ea = parse(src)
    db, _, eb = parse(out)
    if [e[0] for e in ea] != [e[0] for e in eb]:
        raise SystemExit('verify: entry list mismatch')
    for x, y in zip(ea, eb):
        expect = replacements.get(x[0])
        if expect is None:
            expect, _ = body(da, x)
        bb, _ = body(db, y)
        if expect != bb:
            raise SystemExit(f'verify: body mismatch {x[0]}')
    return True


if __name__ == '__main__':
    if len(sys.argv) == 3:
        n, sz = rebuild(sys.argv[1], sys.argv[2])
        verify(sys.argv[1], sys.argv[2])
        print(f'rebuilt {sys.argv[2]}: {n} entries, {sz:,} bytes, verified')
    else:
        raise SystemExit('usage: arc_writer.py <src.arc> <out.arc>')
