import sys, struct, zlib, os, hashlib

MAGIC = b'ARC\x00'
STRIDE = 0x50


def parse(path):
    """解析 MHGU .arc：0x0C 起每 0x50 字节一条目（名字 0x40 + hash/csize/dsize/offset 各 u32）。"""
    d = open(path, 'rb').read()
    if d[:4] != MAGIC:
        raise SystemExit(f'{path}: not an ARC ({d[:4]!r})')
    ver = struct.unpack_from('<H', d, 4)[0]
    entries = []
    pos = 0x0C
    while pos + STRIDE <= len(d):
        name = d[pos:pos + 0x40].split(b'\x00')[0]
        try:
            s = name.decode('ascii')
        except UnicodeDecodeError:
            break
        if not s or '\\' not in s:
            break
        h, csize, dsize, off = struct.unpack_from('<4I', d, pos + 0x40)
        if csize and off + csize <= len(d):
            entries.append((s, h, csize, dsize, off))
        pos += STRIDE
    return d, ver, entries


def body(d, e):
    _, _, csize, dsize, off = e
    raw = d[off:off + csize]
    try:
        return zlib.decompress(raw), 'zlib'
    except zlib.error:
        return raw, 'raw'


def cmd_list(path):
    d, ver, es = parse(path)
    print(f'{path}\n  version={ver:#x}  entries={len(es)}  size={len(d):,}')
    for s, h, cs, ds, off in es:
        print(f'  {s:<52} csize={cs:<8} dsize={ds:<8} off={off:#08x} hash={h:#010x}')


def cmd_extract(path, outdir):
    d, ver, es = parse(path)
    ok = 0
    for e in es:
        s = e[0]
        b, tag = body(d, e)
        dst = os.path.join(outdir, s.replace('\\', '/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as f:
            f.write(b)
        ok += 1
    print(f'extracted {ok} -> {outdir}')


def cmd_compare(a, b):
    da, va, ea = parse(a)
    db, vb, eb = parse(b)
    ma = {e[0]: e for e in ea}
    mb = {e[0]: e for e in eb}
    only_a = sorted(set(ma) - set(mb))
    only_b = sorted(set(mb) - set(ma))
    changed, same = [], []
    for name in sorted(set(ma) & set(mb)):
        ba, _ = body(da, ma[name])
        bb, _ = body(db, mb[name])
        if hashlib.sha1(ba).digest() == hashlib.sha1(bb).digest():
            same.append(name)
        else:
            changed.append((name, len(ba), len(bb)))
    print(f'A = {a}  ({len(ea)} entries)')
    print(f'B = {b}  ({len(eb)} entries)')
    print(f'same={len(same)}  changed={len(changed)}  only_A={len(only_a)}  only_B={len(only_b)}')
    if only_a:
        print('\nonly in A:')
        for n in only_a: print('  ', n)
    if only_b:
        print('\nonly in B:')
        for n in only_b: print('  ', n)
    if changed:
        print('\nchanged (A size -> B size):')
        for n, sa, sb in changed:
            print(f'  {n:<52} {sa:>9} -> {sb:>9}  ({sb - sa:+d})')


if __name__ == '__main__':
    if len(sys.argv) < 3:
        raise SystemExit('usage: arc_tool.py list <arc> | extract <arc> <dir> | compare <arcA> <arcB>')
    mode = sys.argv[1]
    if mode == 'list':
        cmd_list(sys.argv[2])
    elif mode == 'extract':
        cmd_extract(sys.argv[2], sys.argv[3])
    elif mode == 'compare':
        cmd_compare(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(f'unknown mode {mode}')
