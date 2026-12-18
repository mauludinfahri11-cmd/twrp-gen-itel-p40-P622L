#!/usr/bin/env python3
"""
vendorboot.py - packaging & validasi vendor_boot v4 untuk itel P40 (P662L, Unisoc SC9863A)

Metode: platform ramdisk STOCK dipertahankan byte-per-byte (fragmen type 1 / PLATFORM),
recovery ramdisk TWRP ditambahkan sebagai fragmen terpisah (type 2 / RECOVERY, nama "recovery").
Image dirakit dengan mkbootimg resmi AOSP (bukan format buatan sendiri), lalu diberi
AVB hash footer (avbtool resmi) sesuai ukuran partisi vendor_boot (64 MiB).

Subcommand:
  reference  buat stock_reference.json dari vendor_boot stock
  pack       rakit vendor_boot.img (+ image kontrol "platform saja")
  validate   validasi image terhadap stock; tulis laporan JSON + Markdown; exit 1 bila ada FAIL

Dependensi: python3 (stdlib) + paket pip `lz4`.
Skrip ini TIDAK pernah melakukan flashing apa pun.
"""
import argparse, collections, hashlib, json, os, shutil, struct, subprocess, sys, tempfile

try:
    import lz4.block
except ImportError:
    sys.exit("Butuh paket python 'lz4':  python3 -m pip install lz4")

# ----------------------------------------------------------------------------- util
def sha256(b):
    return hashlib.sha256(b).hexdigest()

def read(p):
    with open(p, 'rb') as f:
        return f.read()

def align(x, a):
    return (x + a - 1) // a * a

VB_MAGIC = b'VNDRBOOT'
VB_HDR_V4_SIZE = 2128
VB_TABLE_ENTRY_SIZE = 108
TYPE_PLATFORM, TYPE_RECOVERY = 1, 2
PARTITION_SIZE = 64 * 1024 * 1024

# ----------------------------------------------------------------------------- LZ4 legacy
LZ4L_MAGIC = 0x184C2102
LZ4L_CHUNK = 8 * 1024 * 1024

def lz4l_decode(blob):
    """Decode strict LZ4 legacy stream. Raises ValueError bila terpotong/rusak."""
    if blob[:4] != struct.pack('<I', LZ4L_MAGIC):
        raise ValueError('bukan LZ4 legacy (magic salah)')
    p, n, out = 0, len(blob), []
    while p < n:
        if n - p < 4:
            raise ValueError('stream terpotong: sisa %d byte' % (n - p))
        v, = struct.unpack_from('<I', blob, p); p += 4
        if v == LZ4L_MAGIC:
            continue
        if v == 0 or p + v > n:
            raise ValueError('blok terpotong/tidak valid @%d (ukuran %d)' % (p - 4, v))
        out.append(lz4.block.decompress(blob[p:p + v], uncompressed_size=LZ4L_CHUNK))
        p += v
    return b''.join(out)

def lz4l_encode(raw):
    out = [struct.pack('<I', LZ4L_MAGIC)]
    for i in range(0, len(raw), LZ4L_CHUNK):
        c = lz4.block.compress(raw[i:i + LZ4L_CHUNK], mode='high_compression',
                               compression=12, store_size=False)
        out.append(struct.pack('<I', len(c)) + c)
    return b''.join(out)

# ----------------------------------------------------------------------------- cpio (newc)
def cpio_parse(raw):
    """-> (entries, tail_is_zero). entries: dict(name, f[13 field], data)."""
    ents, p = [], 0
    while True:
        if raw[p:p + 6] != b'070701':
            raise ValueError('magic cpio salah @%d' % p)
        f = [int(raw[p + 6 + 8 * i:p + 14 + 8 * i], 16) for i in range(13)]
        nsz, fsz = f[11], f[6]
        name = raw[p + 110:p + 110 + nsz - 1].decode()
        ds = (p + 110 + nsz + 3) & ~3
        data = raw[ds:ds + fsz]
        if len(data) != fsz:
            raise ValueError('cpio terpotong pada %s' % name)
        p = (ds + fsz + 3) & ~3
        if name == 'TRAILER!!!':
            return ents, not any(raw[p:])
        ents.append(dict(name=name, f=f, data=data))

def cpio_build(ents):
    out = bytearray()
    def emit(name, f, data):
        nb = name.encode() + b'\0'
        f = list(f); f[6] = len(data); f[11] = len(nb)
        out.extend(b'070701' + ''.join('%08x' % x for x in f).encode())
        out.extend(nb); out.extend(b'\0' * ((-(110 + len(nb))) % 4))
        out.extend(data); out.extend(b'\0' * ((-len(data)) % 4))
    for e in ents:
        emit(e['name'], e['f'], e['data'])
    emit('TRAILER!!!', [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b'')
    out.extend(b'\0' * ((-len(out)) % 256))
    return bytes(out)

def mode(e): return e['f'][1]
def ftype(e):
    return {0o100000: 'f', 0o040000: 'd', 0o120000: 'l', 0o020000: 'c', 0o060000: 'b'}.get(mode(e) & 0o170000, '?')

# ----------------------------------------------------------------------------- ELF (minimal)
def elf_info(d):
    if d[:4] != b'\x7fELF' or d[5] != 1:
        return None
    cls = {1: 32, 2: 64}.get(d[4])
    if cls is None:
        return None
    machine, = struct.unpack_from('<H', d, 18)
    if cls == 32:
        phoff, = struct.unpack_from('<I', d, 28); phes, phn = struct.unpack_from('<HH', d, 42)
    else:
        phoff, = struct.unpack_from('<Q', d, 32); phes, phn = struct.unpack_from('<HH', d, 54)
    loads, dyn, interp = [], None, None
    for i in range(phn):
        o = phoff + i * phes
        if cls == 32:
            t, off, va, _pa, fsz, _msz, _fl, _al = struct.unpack_from('<IIIIIIII', d, o)
        else:
            t, _fl, off, va, _pa, fsz, _msz, _al = struct.unpack_from('<IIQQQQQQ', d, o)
        if t == 1: loads.append((va, off, fsz))
        elif t == 2: dyn = (off, fsz)
        elif t == 3: interp = d[off:off + fsz].split(b'\0')[0].decode()
    def v2o(va):
        for lva, loff, lsz in loads:
            if lva <= va < lva + lsz: return va - lva + loff
    needed = []
    if dyn:
        off, sz = dyn; ent = 8 if cls == 32 else 16
        tags = []
        for p in range(off, min(off + sz, len(d) - ent), ent):
            tag, val = struct.unpack_from('<iI' if cls == 32 else '<qQ', d, p)
            if tag == 0: break
            tags.append((tag, val))
        st = next((v for t, v in tags if t == 5), None)
        so = v2o(st) if st is not None else None
        if so is not None:
            needed = [d[so + v:so + v + 256].split(b'\0')[0].decode() for t, v in tags if t == 1]
    return dict(cls=cls, machine={40: 'ARM', 183: 'AARCH64'}.get(machine, str(machine)),
                interp=interp, needed=needed)

# ----------------------------------------------------------------------------- vendor_boot v4
def parse_vendor_boot(d):
    if d[:8] != VB_MAGIC:
        raise ValueError('magic bukan VNDRBOOT')
    ver, page, kaddr, raddr, vrsz = struct.unpack_from('<IIIII', d, 8)
    cmd = d[28:28 + 2048].split(b'\0')[0].decode()
    tags, = struct.unpack_from('<I', d, 28 + 2048)
    name = d[2080:2096].split(b'\0')[0].decode()
    hsz, dsz, daddr, tsz, tnum, tesz, bcsz = struct.unpack_from('<IIQIIII', d, 2096)
    h = dict(version=ver, page=page, kernel_addr=kaddr, ramdisk_addr=raddr, vendor_ramdisk_size=vrsz,
             cmdline=cmd, tags_addr=tags, name=name, header_size=hsz, dtb_size=dsz, dtb_addr=daddr,
             table_size=tsz, table_num=tnum, table_entry_size=tesz, bootconfig_size=bcsz)
    if ver != 4:
        return h, [], dict(), b''
    o_rd = align(hsz, page)
    o_dtb = o_rd + align(vrsz, page)
    o_tbl = o_dtb + align(dsz, page)
    o_bc = o_tbl + align(tsz, page)
    end = o_bc + align(bcsz, page)
    lay = dict(o_rd=o_rd, o_dtb=o_dtb, o_tbl=o_tbl, o_bc=o_bc, end=end)
    ents = []
    for i in range(tnum):
        e = d[o_tbl + i * tesz:o_tbl + (i + 1) * tesz]
        if len(e) < 44:
            raise ValueError('tabel fragmen terpotong')
        sz, ofs, typ = struct.unpack_from('<III', e, 0)
        ents.append(dict(size=sz, offset=ofs, type=typ, name=e[12:44].split(b'\0')[0].decode(),
                         board_id=struct.unpack_from('<16I', e, 44)))
    return h, ents, lay, d[o_dtb:o_dtb + dsz]

def fragment_bytes(d, lay, e):
    return d[lay['o_rd'] + e['offset']:lay['o_rd'] + e['offset'] + e['size']]

# ----------------------------------------------------------------------------- AVB footer
AVB_ALGOS = {0: 'NONE', 1: 'SHA256_RSA2048', 2: 'SHA256_RSA4096', 3: 'SHA256_RSA8192',
             4: 'SHA512_RSA2048', 5: 'SHA512_RSA4096', 6: 'SHA512_RSA8192'}

def parse_avb_footer(d):
    ft = d[-64:]
    if ft[:4] != b'AVBf':
        return None
    maj, mn, orig, vbo, vbs = struct.unpack_from('>IIQQQ', ft, 4)
    vb = d[vbo:vbo + vbs]
    if vb[:4] != b'AVB0':
        return dict(error='vbmeta magic salah', original_image_size=orig, vbmeta_offset=vbo, vbmeta_size=vbs)
    (_m, _a, _b, auth, aux, algo, _ho, _hs, _so, _ss, pko, pks, _pm, _pms, dso, dss,
     rb, flags, _rbl) = struct.unpack_from('>4sIIQQIQQQQQQQQQQQII', vb, 0)
    auxb = vb[256 + auth:256 + auth + aux]
    r = dict(version='%d.%d' % (maj, mn), original_image_size=orig, vbmeta_offset=vbo, vbmeta_size=vbs,
             algorithm=AVB_ALGOS.get(algo, str(algo)), rollback_index=rb, vbmeta_flags=flags,
             pubkey_sha1=hashlib.sha1(auxb[pko:pko + pks]).hexdigest() if pks else None,
             hash_desc=None, props={})
    p = dso
    while p < dso + dss:
        tag, nb = struct.unpack_from('>QQ', auxb, p)
        body = auxb[p + 16:p + 16 + nb]
        if tag == 2:
            ims, = struct.unpack_from('>Q', body, 0)
            alg = body[8:40].split(b'\0')[0].decode()
            pnl, sl, dl = struct.unpack_from('>III', body, 40)
            pn = body[116:116 + pnl].decode()
            salt = body[116 + pnl:116 + pnl + sl]
            dig = body[116 + pnl + sl:116 + pnl + sl + dl]
            r['hash_desc'] = dict(partition=pn, image_size=ims, alg=alg, salt=salt.hex(), digest=dig.hex(),
                                  digest_ok=(hashlib.new(alg, salt + d[:ims]).digest() == dig))
        elif tag == 0:
            kn, vn = struct.unpack_from('>QQ', body, 0)
            k = body[16:16 + kn].decode(); v = body[16 + kn + 1:16 + kn + 1 + vn].decode()
            r['props'][k] = v
        p += 16 + ((nb + 7) // 8 * 8)
    return r

# ----------------------------------------------------------------------------- tool lookup / run
def tool_cmd(path):
    if path.endswith('.py'):
        return [sys.executable, path]
    return [path]

def run(cmd):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode != 0:
        sys.exit('Perintah gagal (%d): %s\n%s' % (r.returncode, ' '.join(cmd), r.stdout))
    return r.stdout

# ============================================================================= reference
def load_stock_cpio(path):
    ents, tail_ok = cpio_parse(lz4l_decode(read(path)))
    return {e['name']: e for e in ents}, len(ents), tail_ok

def cmd_reference(a):
    d = read(a.stock_image)
    h, ents, lay, dtb = parse_vendor_boot(d)
    assert h['version'] == 4 and len(ents) == 1, 'stock harus v4 dengan 1 fragmen platform'
    plat = fragment_bytes(d, lay, ents[0])
    if a.stock_ramdisk:
        assert read(a.stock_ramdisk) == plat, 'file ramdisk stock TIDAK sama dengan fragmen di vendor_boot stock'
    S, n, _ = load_stock_cpio_from_bytes(plat)
    avb = parse_avb_footer(d)
    mods = {k: sha256(v['data']) for k, v in S.items() if k.startswith('lib/modules/') and ftype(v) == 'f'}
    fs = {k: sha256(v['data']) for k, v in S.items() if k.startswith('first_stage_ramdisk/') and ftype(v) == 'f'}
    elf_stock = collections.Counter(
        '%s/%d' % (i['machine'], i['cls']) for k, v in S.items()
        if ftype(v) == 'f' and not k.endswith('.ko') and (i := elf_info(v['data'])))
    rfstab = S['system/etc/recovery.fstab']['data']
    ref = dict(
        schema=1, device='itel P40 (P662L)', firmware='GL-V372-20230318', soc='Unisoc SC9863A (sp9863a)',
        header=dict(magic='VNDRBOOT', version=4, page_size=h['page'], kernel_addr=h['kernel_addr'],
                    ramdisk_addr=h['ramdisk_addr'], tags_addr=h['tags_addr'], dtb_addr=h['dtb_addr'],
                    header_size=h['header_size'], name=h['name'], vendor_cmdline=h['cmdline'],
                    bootconfig_size=h['bootconfig_size'], table_entry_size=h['table_entry_size']),
        dtb=dict(size=len(dtb), sha256=sha256(dtb)),
        platform_ramdisk=dict(size=len(plat), sha256=sha256(plat), cpio_entries=n,
                              table_type=ents[0]['type'], table_name=ents[0]['name'], compression='lz4-legacy'),
        stock_image=dict(file_size=len(d), used_region_bytes=lay['end'],
                         used_region_sha256=sha256(d[:lay['end']]), file_sha256=sha256(d)),
        partition=dict(vendor_boot_size=PARTITION_SIZE, active_slot='_a'),
        confirmed_partitions={  # dikonfirmasi pemilik perangkat (bukan hasil analisis file)
            'boot_a': '/dev/block/mmcblk0p40', 'boot_b': '/dev/block/mmcblk0p41',
            'vendor_boot_a': '/dev/block/mmcblk0p42', 'vendor_boot_b': '/dev/block/mmcblk0p43',
            'vbmeta_a': '/dev/block/mmcblk0p50', 'vbmeta_b': '/dev/block/mmcblk0p51'},
        avb_stock=dict(algorithm=avb['algorithm'], pubkey_sha1=avb['pubkey_sha1'],
                       original_image_size=avb['original_image_size'], vbmeta_size=avb['vbmeta_size'],
                       rollback_index=avb['rollback_index'], hash_descriptor_partition=avb['hash_desc']['partition'],
                       props=avb['props']),
        stock_userspace_elf=dict(elf_stock),
        first_stage_files=fs,
        kernel_modules=mods,
        recovery_fstab_sha256=sha256(rfstab),
        stock_fstab_by_name=sorted({l.split()[0].split('/dev/block/by-name/')[1] for l in rfstab.decode().splitlines()
                                    if l.split() and l.split()[0].startswith('/dev/block/by-name/')}),
        sepolicy_sha256=sha256(S['sepolicy']['data']) if 'sepolicy' in S else None,
    )
    with open(a.output, 'w') as f:
        json.dump(ref, f, indent=2, sort_keys=True); f.write('\n')
    print('reference ditulis:', a.output)

def load_stock_cpio_from_bytes(blob):
    ents, tail_ok = cpio_parse(lz4l_decode(blob))
    return {e['name']: e for e in ents}, len(ents), tail_ok

# ============================================================================= pack
def sanitize_recovery(blob, report):
    """Hapus first_stage_ramdisk/** dari recovery cpio (platform stock yang menyediakannya).
    Bila tidak ada yang dihapus, blob dikembalikan UTUH (tanpa kompres ulang)."""
    ents, tail_ok = cpio_parse(lz4l_decode(blob))
    drop = [e for e in ents if e['name'] == 'first_stage_ramdisk' or e['name'].startswith('first_stage_ramdisk/')]
    if not drop:
        report['sanitized'] = False
        return blob
    if any(e['f'][4] > 1 for e in drop):
        sys.exit('entri first_stage_ramdisk memiliki hardlink; sanitasi dibatalkan')
    keep = [e for e in ents if e not in drop]
    new = cpio_build(keep)
    chk, _ = cpio_parse(new)
    assert [(x['name'], x['f'][:6] + x['f'][7:11], x['data']) for x in chk] == \
           [(x['name'], x['f'][:6] + x['f'][7:11], x['data']) for x in keep], 'verifikasi sanitasi gagal'
    report['sanitized'] = True
    report['dropped_entries'] = [e['name'] for e in drop]
    return lz4l_encode(new)

def assemble(a, ref, plat_path, dtb_path, rec_path, out_path):
    h = ref['header']
    cmd = tool_cmd(a.mkbootimg) + [
        '--header_version', '4', '--base', '0x0',
        '--kernel_offset', hex(h['kernel_addr']), '--ramdisk_offset', hex(h['ramdisk_addr']),
        '--tags_offset', hex(h['tags_addr']), '--dtb_offset', hex(h['dtb_addr']),
        '--pagesize', str(h['page_size']), '--dtb', dtb_path,
        '--vendor_cmdline', h['vendor_cmdline'], '--vendor_ramdisk', plat_path]
    if rec_path:
        cmd += ['--ramdisk_type', 'RECOVERY', '--ramdisk_name', 'recovery', '--vendor_ramdisk_fragment', rec_path]
    cmd += ['--vendor_boot', out_path]
    run(cmd)
    salt = sha256((sha256(read(plat_path)) + (sha256(read(rec_path)) if rec_path else '') + 'P662L').encode())
    fp = ref['avb_stock']['props'].get('com.android.build.vendor_boot.fingerprint')
    cmd2 = tool_cmd(a.avbtool) + ['add_hash_footer', '--image', out_path,
                                  '--partition_size', str(ref['partition']['vendor_boot_size']),
                                  '--partition_name', 'vendor_boot', '--algorithm', 'NONE', '--salt', salt]
    if fp:
        cmd2 += ['--prop', 'com.android.build.vendor_boot.fingerprint:' + fp]
    run(cmd2)
    return cmd, cmd2

def cmd_pack(a):
    ref = json.load(open(a.reference))
    plat = read(a.stock_ramdisk)
    if sha256(plat) != ref['platform_ramdisk']['sha256']:
        sys.exit('SHA-256 ramdisk stock tidak cocok dengan referensi (%s)' % sha256(plat))
    dtb = read(a.dtb)
    if sha256(dtb) != ref['dtb']['sha256']:
        sys.exit('DTB tidak cocok dengan DTB stock')
    built = read(a.built_image)
    h, ents, lay, _ = parse_vendor_boot(built)
    rec = [e for e in ents if e['type'] == TYPE_RECOVERY and e['name'] == 'recovery']
    if h['version'] != 4 or len(rec) != 1 or rec[0]['size'] == 0:
        sys.exit('image hasil build tidak punya tepat satu fragmen recovery (type 2, nama "recovery") yang tidak kosong')
    rec_blob = fragment_bytes(built, lay, rec[0])
    lz4l_decode(rec_blob)  # harus utuh
    os.makedirs(a.outdir, exist_ok=True)
    diag = os.path.join(a.outdir, 'diagnostic'); os.makedirs(diag, exist_ok=True)
    man = dict(inputs=dict(stock_ramdisk_sha256=sha256(plat), dtb_sha256=sha256(dtb),
                           built_image_sha256=sha256(built), built_recovery_fragment_sha256=sha256(rec_blob)))
    rec_final = sanitize_recovery(rec_blob, man)
    man['final_recovery_fragment_sha256'] = sha256(rec_final)
    with tempfile.TemporaryDirectory() as td:
        pp, dp, rp = (os.path.join(td, n) for n in ('platform.lz4', 'dtb.img', 'recovery.lz4'))
        for p, b in ((pp, plat), (dp, dtb), (rp, rec_final)):
            open(p, 'wb').write(b)
        out = os.path.join(a.outdir, 'vendor_boot.img')
        man['mkbootimg_cmd'], man['avbtool_cmd'] = assemble(a, ref, pp, dp, rp, out)
        ctl = os.path.join(diag, 'vendor_boot_control_platform_only.img')
        assemble(a, ref, pp, dp, None, ctl)
    for p in (out, ctl):
        s = sha256(read(p)); man[os.path.relpath(p, a.outdir)] = s
        open(p + '.sha256', 'w').write('%s  %s\n' % (s, os.path.basename(p)))
    json.dump(man, open(os.path.join(a.outdir, 'pack_manifest.json'), 'w'), indent=2)
    print('vendor_boot.img      sha256', man['vendor_boot.img'])
    print('control (diagnostic) sha256', man['diagnostic/vendor_boot_control_platform_only.img'])
    if man.get('sanitized'):
        print('sanitasi recovery: %d entri first_stage_ramdisk dibuang' % len(man['dropped_entries']))

# ============================================================================= validate
class Report:
    def __init__(s): s.rows = []
    def add(s, cid, st, title, detail=''):
        s.rows.append(dict(id=cid, status=st, title=title, detail=detail))
    def ok(s, cid, cond, title, detail='', fail='FAIL'):
        s.add(cid, 'PASS' if cond else fail, title, detail)
        return cond
    def count(s, st): return sum(1 for r in s.rows if r['status'] == st)

def cmd_validate(a):
    ref = json.load(open(a.reference))
    R = Report()
    d = read(a.image)
    H = ref['header']
    stock = None
    if a.stock_image:
        stock = parse_vendor_boot(read(a.stock_image))
    # ---- header
    try:
        h, ents, lay, dtb = parse_vendor_boot(d)
    except Exception as ex:
        R.add('H00', 'FAIL', 'Header dapat di-parse', str(ex)); return finish(a, R, ref, d, None, None, None)
    R.ok('H01', d[:8] == VB_MAGIC, 'Magic = VNDRBOOT')
    R.ok('H02', h['version'] == 4, 'Header version = 4', 'nilai: %d' % h['version'])
    if h['version'] != 4:
        return finish(a, R, ref, d, h, ents, lay)
    R.ok('H03', h['header_size'] == VB_HDR_V4_SIZE == H['header_size'], 'header_size = 2128 (v4)', str(h['header_size']))
    R.ok('H04', h['page'] == H['page_size'] == 4096, 'Page size = 4096', str(h['page']))
    R.ok('H05', h['kernel_addr'] == H['kernel_addr'], 'Kernel load address = stock (0x8000)', hex(h['kernel_addr']))
    R.ok('H06', h['ramdisk_addr'] == H['ramdisk_addr'], 'Ramdisk load address = stock (0x05400000)', hex(h['ramdisk_addr']))
    R.ok('H07', h['tags_addr'] == H['tags_addr'], 'Tags address = stock (0x100)', hex(h['tags_addr']))
    R.ok('H08', h['dtb_addr'] == H['dtb_addr'], 'DTB address = stock (0x01f00000)', hex(h['dtb_addr']))
    R.ok('H09', h['cmdline'] == H['vendor_cmdline'], 'Vendor cmdline = stock', repr(h['cmdline']))
    R.ok('H10', h['name'] == H['name'] and h['bootconfig_size'] == 0, 'name kosong & bootconfig_size = 0 (seperti stock)')
    expect_n = 1 if a.expect == 'control' else 2
    R.ok('H11', h['table_num'] == expect_n and h['table_entry_size'] == VB_TABLE_ENTRY_SIZE
         and h['table_size'] == expect_n * VB_TABLE_ENTRY_SIZE,
         'Fragment table: %d entri x %d byte' % (expect_n, VB_TABLE_ENTRY_SIZE),
         'num=%d entry_size=%d table_size=%d' % (h['table_num'], h['table_entry_size'], h['table_size']))
    # ---- ukuran & layout
    R.ok('S01', len(d) == ref['partition']['vendor_boot_size'], 'Ukuran file = 64 MiB tepat (= partisi vendor_boot)',
         '%d byte' % len(d))
    R.ok('S02', lay['end'] <= len(d) - 4096,
         'Layout (header+ramdisk+dtb+tabel) muat di partisi', 'akhir layout %d; sisa %d byte' % (lay['end'], len(d) - lay['end']))
    tot = sum(e['size'] for e in ents)
    R.ok('S03', tot == h['vendor_ramdisk_size'], 'Total ukuran fragmen = vendor_ramdisk_size', '%d vs %d' % (tot, h['vendor_ramdisk_size']))
    # ---- DTB
    R.ok('D01', len(dtb) == ref['dtb']['size'] and sha256(dtb) == ref['dtb']['sha256'], 'DTB identik dengan DTB stock',
         'sha256 %s' % sha256(dtb))
    if a.dtb:
        R.ok('D02', read(a.dtb) == dtb, 'DTB identik dengan prebuilt/dtb.img di device tree')
    # ---- fragmen
    frags, raws = [], []
    cur = 0
    for i, e in enumerate(ents):
        within = e['offset'] + e['size'] <= h['vendor_ramdisk_size']
        contiguous = e['offset'] == cur
        R.ok('F0%d' % (i + 1) + 'a', within and contiguous and e['size'] > 0,
             'Fragmen %d (%s): offset/ukuran valid, berurutan, tidak kosong' % (i, e['name'] or 'platform'),
             'type=%d name=%r offset=%d size=%d' % (e['type'], e['name'], e['offset'], e['size']))
        cur = e['offset'] + e['size']
        blob = fragment_bytes(d, lay, e)
        try:
            raw = lz4l_decode(blob)
            cents, tail_ok = cpio_parse(raw)
            R.ok('F0%d' % (i + 1) + 'b', tail_ok and len(cents) > 0, 'Fragmen %d: LZ4 legacy utuh + CPIO terbaca sampai TRAILER' % i,
                 '%d entri, cpio %d byte' % (len(cents), len(raw)))
        except Exception as ex:
            R.add('F0%d' % (i + 1) + 'b', 'FAIL', 'Fragmen %d: LZ4/CPIO' % i, str(ex)); cents = []; raw = b''
        frags.append(dict(e=e, blob=blob, ents=cents, raw_len=len(raw), map={x['name']: x for x in cents}))
    if not ents:
        return finish(a, R, ref, d, h, ents, lay)
    p0 = frags[0]
    R.ok('F10', p0['e']['type'] == TYPE_PLATFORM and p0['e']['name'] == ref['platform_ramdisk']['table_name'] and p0['e']['offset'] == 0,
         'Fragmen 0 = PLATFORM (type 1), nama kosong, offset 0', 'type=%d name=%r' % (p0['e']['type'], p0['e']['name']))
    R.ok('F11', p0['e']['size'] == ref['platform_ramdisk']['size'] and sha256(p0['blob']) == ref['platform_ramdisk']['sha256'],
         'Platform fragment BYTE-IDENTIK dengan ramdisk stock', 'sha256 %s' % sha256(p0['blob']))
    if a.stock_ramdisk:
        R.ok('F12', read(a.stock_ramdisk) == p0['blob'], 'Platform fragment identik dengan prebuilt/vendor_ramdisk_stock.cpio.lz4')
    R.ok('F13', len(p0['ents']) == ref['platform_ramdisk']['cpio_entries'], 'Platform CPIO = %d entri (seperti stock)' % ref['platform_ramdisk']['cpio_entries'],
         str(len(p0['ents'])))
    P = p0['map']
    # first-stage helper (kunci analisis Android 12: SwitchRoot ke /first_stage_ramdisk saat force_normal_boot=1)
    missing = [k for k, hsh in ref['first_stage_files'].items() if k not in P or sha256(P[k]['data']) != hsh]
    R.ok('P01', not missing, 'Helper first-stage stock utuh (%d file: linker, e2fsck, snapuserd, libs, fstab ber-AVB)' % len(ref['first_stage_files']),
         'hilang/berubah: %s' % missing[:5] if missing else '')
    avbflags = [k for k in P if k.startswith('first_stage_ramdisk/fstab.') and b'avb' in P[k]['data']]
    R.ok('P02', len(avbflags) > 0, 'Fstab first-stage mempertahankan flag AVB stock', '%d fstab mengandung "avb"' % len(avbflags))
    R_ = None
    if a.expect == 'control':
        R.ok('F20', len(ents) == 1, 'Image kontrol: hanya fragmen platform (tanpa recovery)')
    else:
        p1 = frags[1] if len(frags) > 1 else None
        if not p1:
            R.add('F20', 'FAIL', 'Fragmen recovery ada'); return finish(a, R, ref, d, h, ents, lay)
        e1 = p1['e']
        R.ok('F20', e1['type'] == TYPE_RECOVERY and e1['name'] == 'recovery' and e1['offset'] == p0['e']['size'],
             'Fragmen 1 = RECOVERY (type 2), nama "recovery", offset tepat setelah platform',
             'type=%d name=%r offset=%d' % (e1['type'], e1['name'], e1['offset']))
        R.ok('F21', all(b == 0 for b in e1['board_id']) and all(b == 0 for b in p0['e']['board_id']), 'board_id fragmen = 0 (tanpa filter board)')
        R_ = p1['map']
        names = set(R_)
        def isfile(n): return n in R_ and ftype(R_[n]) == 'f'
        # --- TWRP
        rec_bin = R_.get('system/bin/recovery')
        is_twrp = bool(rec_bin) and (b'TeamWin' in rec_bin['data'] or b'TWRP' in rec_bin['data'])
        stock_is_twrp = (b'TeamWin' in P['system/bin/recovery']['data']) if 'system/bin/recovery' in P else False
        R.ok('R01', is_twrp and any(n.startswith('twres/') for n in names) and 'system/etc/twrp.fstab' in names and not stock_is_twrp,
             'Recovery fragment berisi TWRP (binary recovery ber-marker TWRP, twres/, twrp.fstab); bukan recovery stock')
        need = ['system/bin/init', 'system/bin/recovery', 'system/bin/linker', 'system/lib/libc.so', 'system/lib/libm.so',
                'system/lib/libdl.so', 'system/lib/libc++.so', 'system/etc/twrp.fstab', 'system/etc/recovery.fstab']
        lack = [n for n in need if not isfile(n)]
        init_ok = 'init' in R_ and ftype(R_['init']) == 'l' and R_['init']['data'].decode() == '/system/bin/init'
        R.ok('R02', not lack and init_ok, 'Komponen wajib TWRP ada: /init -> /system/bin/init, recovery, linker, libc/libm/libdl/libc++',
             'hilang: %s' % lack if lack else '')
        # --- ABI
        bad = []; kocls = collections.Counter()
        for n, e in R_.items():
            if ftype(e) != 'f': continue
            i = elf_info(e['data'])
            if not i: continue
            if n.endswith('.ko'): kocls['%s/%d' % (i['machine'], i['cls'])] += 1; continue
            if (i['machine'], i['cls']) != ('ARM', 32): bad.append(n)
        R.ok('R03', not bad and not any(n.startswith('system/lib64') for n in names) and 'system/bin/linker64' not in names,
             'ABI userspace recovery = ARM 32-bit (sama dengan userspace stock); modul kernel = %s' % dict(kocls),
             'bukan ELF32/ARM: %s' % bad[:5] if bad else '')
        # --- dependency closure di tampilan gabungan (platform lalu recovery menimpa)
        merged = dict(P); merged.update(R_)
        files = {n for n, e in merged.items() if ftype(e) in 'fl'}
        libdirs = ('system/lib/', 'vendor/lib/', 'odm/lib/', 'system/lib/hw/')
        miss = collections.defaultdict(set); imiss = set()
        for n, e in R_.items():
            if ftype(e) != 'f' or n.endswith('.ko'): continue
            i = elf_info(e['data'])
            if not i: continue
            if i['interp'] and i['interp'].lstrip('/') not in files: imiss.add(n)
            for s in i['needed']:
                if not any((x + s) in files for x in libdirs): miss[s].add(n)
        R.ok('R04', not miss and not imiss, 'Closure dependensi ELF (DT_NEEDED + PT_INTERP) lengkap pada tampilan gabungan',
             'soname hilang: %s; interp hilang: %s' % (sorted(miss)[:6], sorted(imiss)[:3]) if (miss or imiss) else
             'ELF recovery diperiksa; 0 soname hilang')
        # --- first_stage_ramdisk TIDAK boleh ada di recovery (akan menimpa fstab ber-AVB stock bila bootloader menyatukan fragmen)
        fs_in_rec = [n for n in names if n.startswith('first_stage_ramdisk/') and ftype(R_[n]) != 'd']
        R.ok('R05', not fs_in_rec, 'Recovery fragment tidak membawa first_stage_ramdisk/** (tidak menimpa helper & fstab stock)',
             '%d file: %s' % (len(fs_in_rec), fs_in_rec[:4]) if fs_in_rec else '')
        # --- modul kernel
        modc = [n for n in names if n.startswith('lib/modules/') and ftype(R_[n]) == 'f' and n in P and R_[n]['data'] != P[n]['data']]
        R.ok('R06', not modc, 'lib/modules di recovery tidak berbeda dari stock', 'berbeda: %s' % modc[:4] if modc else '')
        # --- fstab
        rfs = R_.get('system/etc/recovery.fstab'); twf = R_.get('system/etc/twrp.fstab')
        if rfs:
            same = sha256(rfs['data']) == ref['recovery_fstab_sha256']
            R.add('R07', 'PASS' if same else 'WARN', 'recovery.fstab = recovery.fstab stock (termasuk flag avb=)',
                  '' if same else 'berbeda dari stock; di mode recovery first-stage mount dilewati sehingga flag AVB tidak dipakai, tetapi tree seharusnya identik stock')
        stock_names = set(ref['stock_fstab_by_name']) | {'vendor_boot'}
        used = set()
        for src in (rfs, twf):
            if not src: continue
            for line in src['data'].decode(errors='replace').splitlines():
                for tok in line.split():
                    if tok.startswith('/dev/block/by-name/'): used.add(tok.split('/dev/block/by-name/')[1])
        unknown = sorted(used - stock_names)
        R.ok('R08', not unknown and 'recovery' not in used and not any(
            l.split()[:1] in (['/recovery'],) for l in (twf['data'].decode(errors='replace').splitlines() if twf else [])),
             'Fstab hanya memakai nama partisi yang ada di stock (+vendor_boot); tidak ada partisi recovery',
             'tidak dikenal: %s' % unknown if unknown else 'by-name dipakai: %s' % sorted(used))
        tw = twf['data'].decode(errors='replace') if twf else ''
        def line_for(mnt):
            return next((l for l in tw.splitlines() if l.split()[:1] == [mnt]), '')
        ab = {m: line_for(m) for m in ('/boot', '/vendor_boot', '/vbmeta')}
        R.ok('R09', all(l and 'slotselect' in l and '/dev/block/by-name/' in l for l in ab.values()),
             'twrp.fstab: /boot, /vendor_boot, /vbmeta memakai by-name + slotselect (A/B, slot aktif _a)',
             '; '.join(v.strip() for v in ab.values()))
        # --- recovery tidak kosong/terpotong
        R.ok('R10', len(p1['ents']) >= 500 and p1['raw_len'] >= 8 * 1024 * 1024, 'Recovery fragment tidak kosong/terpotong',
             '%d entri, cpio %d byte' % (len(p1['ents']), p1['raw_len']))
        # --- overlay
        conf = [n for n in names if n in P and ftype(R_[n]) != 'd' and (ftype(R_[n]) != ftype(P[n]) or R_[n]['data'] != P[n]['data'])]
        area = collections.Counter('/'.join(n.split('/')[:2]) if n.startswith('system/') else n.split('/')[0] for n in conf)
        R.add('O01', 'INFO', 'Overlay (recovery menimpa platform): %d file berbeda dari stock' % len(conf), 'per area: %s' % dict(area.most_common(8)))
        R.add('O02', 'INFO', 'Sepolicy di recovery %s stock' % ('SAMA dengan' if 'sepolicy' in R_ and sha256(R_['sepolicy']['data']) == ref['sepolicy_sha256'] else 'BERBEDA dari'),
              'init.custom.rc menulis /sys/fs/selinux/enforce 0 hanya di mode recovery')
        # --- tidak ada yang hilang karena packaging
        if a.built_image:
            bh, be, bl, _ = parse_vendor_boot(read(a.built_image))
            br = next((x for x in be if x['type'] == TYPE_RECOVERY), None)
            if br:
                bblob = fragment_bytes(read(a.built_image), bl, br)
                if bblob == p1['blob']:
                    R.add('M01', 'PASS', 'Recovery fragment identik byte-per-byte dengan hasil build (tidak ada mutasi packaging)')
                else:
                    bm = {x['name']: x for x in cpio_parse(lz4l_decode(bblob))[0]}
                    lost = [n for n in bm if n not in R_ and not (n == 'first_stage_ramdisk' or n.startswith('first_stage_ramdisk/'))]
                    altered = [n for n in bm if n in R_ and bm[n]['data'] != R_[n]['data']]
                    R.ok('M01', not lost and not altered, 'Packaging hanya membuang first_stage_ramdisk/** dari recovery; entri lain utuh',
                         'hilang: %s; berubah: %s' % (lost[:3], altered[:3]) if (lost or altered) else
                         '%d entri dibuang, %d entri dipertahankan identik' % (len(bm) - len(R_), len(R_)))
    # ---- perbandingan langsung dengan vendor_boot stock (bila diberikan)
    if stock:
        sh, se, sl, sdtb = stock
        diffs = [k for k in ('version', 'page', 'kernel_addr', 'ramdisk_addr', 'tags_addr', 'dtb_addr', 'cmdline', 'name', 'header_size', 'dtb_size', 'bootconfig_size')
                 if sh[k] != h[k]]
        R.ok('C01', not diffs, 'Header identik dengan vendor_boot stock pada semua field selain ukuran ramdisk/tabel', 'berbeda: %s' % diffs if diffs else '')
        sd = read(a.stock_image)
        if a.expect == 'control':
            R.ok('C02', d[:sl['end']] == sd[:sl['end']],
                 'Image kontrol: %d byte pertama IDENTIK dengan stock (hanya footer AVB yang berbeda)' % sl['end'])
    # ---- AVB
    avb = parse_avb_footer(d)
    if not avb or avb.get('error'):
        R.add('A01', 'FAIL', 'AVB footer valid', (avb or {}).get('error', 'tidak ada footer AVBf'))
    else:
        hd = avb['hash_desc']
        R.ok('A01', bool(hd) and hd['partition'] == 'vendor_boot' and hd['digest_ok'] and avb['original_image_size'] == lay['end'],
             'AVB hash footer valid: partisi "vendor_boot", digest cocok, original_image_size = akhir layout',
             'alg hash %s, image_size %s' % (hd and hd['alg'], hd and hd['image_size']))
        same_alg = avb['algorithm'] == ref['avb_stock']['algorithm'] and avb['pubkey_sha1'] == ref['avb_stock']['pubkey_sha1']
        R.add('A02', 'PASS' if same_alg else 'WARN', 'Tanda tangan AVB = kunci stock',
              'stock: %s (key sha1 %s); image ini: %s. Kunci OEM tidak tersedia, jadi footer tidak bisa ditandatangani ulang. '
              'Apakah bootloader menolak ini TIDAK dapat dibuktikan dari file; gunakan image kontrol untuk mengisolasi.' %
              (ref['avb_stock']['algorithm'], ref['avb_stock']['pubkey_sha1'], avb['algorithm']))
    return finish(a, R, ref, d, h, ents, lay, frags if ents else [], avb)

def finish(a, R, ref, d, h, ents, lay, frags=None, avb=None):
    os.makedirs(a.report_dir, exist_ok=True)
    verdict = 'FAIL' if R.count('FAIL') else ('PASS-with-warnings' if R.count('WARN') else 'PASS')
    info = dict(image=os.path.basename(a.image), expect=a.expect, size=len(d), sha256=sha256(d), verdict=verdict,
                counts={k: R.count(k) for k in ('PASS', 'FAIL', 'WARN', 'INFO')}, checks=R.rows)
    json.dump(info, open(os.path.join(a.report_dir, 'validation_report.json'), 'w'), indent=2)
    md = ['# Laporan validasi vendor_boot — itel P40 (P662L)', '',
          '**Hasil: %s**  (PASS %d · FAIL %d · WARN %d · INFO %d)' % (verdict, *[R.count(k) for k in ('PASS', 'FAIL', 'WARN', 'INFO')]), '',
          '- Image: `%s` (%s) — %d byte' % (info['image'], 'kontrol: platform saja' if a.expect == 'control' else 'kandidat: platform stock + recovery TWRP', len(d)),
          '- SHA-256: `%s`' % info['sha256'], '']
    if h and h['version'] == 4 and ents:
        md += ['## Fragmen', '', '| # | type | nama | offset | ukuran | sha256 |', '|--|--|--|--|--|--|']
        for i, e in enumerate(ents):
            md.append('| %d | %d | %s | %d | %d | `%s…` |' % (i, e['type'], e['name'] or '(kosong)', e['offset'], e['size'],
                                                         sha256(fragment_bytes(d, lay, e))[:16]))
        md.append('')
    md += ['## Pemeriksaan', '', '| ID | Status | Pemeriksaan | Rincian |', '|--|--|--|--|']
    for r in R.rows:
        md.append('| %s | **%s** | %s | %s |' % (r['id'], r['status'], r['title'], r['detail'].replace('|', '\\|').replace('\n', ' ')))
    md += ['', '## Batas kesimpulan', '',
           'Semua pemeriksaan di atas bersifat **struktural** (format, isi, kesesuaian dengan stock). '
           'PASS **bukan bukti** image akan boot: perilaku bootloader Unisoc terhadap fragment table v4 dan terhadap footer AVB '
           'yang tidak ditandatangani kunci OEM hanya bisa dibuktikan lewat uji pada perangkat (lihat petunjuk uji).', '']
    open(os.path.join(a.report_dir, 'validation_report.md'), 'w').write('\n'.join(md))
    print('\n'.join('%-5s %-5s %s' % (r['id'], r['status'], r['title']) for r in R.rows))
    print('\nHASIL: %s   (PASS %d, FAIL %d, WARN %d, INFO %d)' % (verdict, *[R.count(k) for k in ('PASS', 'FAIL', 'WARN', 'INFO')]))
    sys.exit(1 if R.count('FAIL') else 0)

# ============================================================================= main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('reference'); r.add_argument('--stock-image', required=True)
    r.add_argument('--stock-ramdisk'); r.add_argument('--output', required=True); r.set_defaults(fn=cmd_reference)
    k = sp.add_parser('pack')
    k.add_argument('--reference', required=True); k.add_argument('--stock-ramdisk', required=True)
    k.add_argument('--dtb', required=True); k.add_argument('--built-image', required=True)
    k.add_argument('--mkbootimg', required=True); k.add_argument('--avbtool', required=True)
    k.add_argument('--outdir', required=True); k.set_defaults(fn=cmd_pack)
    v = sp.add_parser('validate')
    v.add_argument('--image', required=True); v.add_argument('--reference', required=True)
    v.add_argument('--expect', choices=('candidate', 'control'), default='candidate')
    v.add_argument('--stock-image'); v.add_argument('--stock-ramdisk'); v.add_argument('--dtb')
    v.add_argument('--built-image'); v.add_argument('--report-dir', required=True); v.set_defaults(fn=cmd_validate)
    a = ap.parse_args(); a.fn(a)

if __name__ == '__main__':
    main()
