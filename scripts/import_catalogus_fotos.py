"""
AKROH PIM — Catalogusfoto's (PSD/PNG/JPG) omzetten naar WebP en koppelen
=======================================================================
Gebruik (vanuit de PIM-map):
    python scripts/import_catalogus_fotos.py ["T:/Catalogue/Catalogus 2026"]
        Stap 1: zoekt beelden met een artikelnummer in de naam (oud 399xxx of
        nieuw B01234, of in HANDMATIG), zet ze om naar WebP en maakt een
        koppelplan + rapport. Wijzigt NIETS in het PIM.
    python scripts/import_catalogus_fotos.py --uitvoeren
        Stap 2: koppelt het plan in het PIM en maakt de beeldbank-export.
    python scripts/import_catalogus_fotos.py --export
        Alleen de beeldbank-export opnieuw maken.
    python scripts/import_catalogus_fotos.py --vrijstaand
        ALLE foto's in het PIM vrijstaand maken (bv. na een zip-import).

Bij het omzetten:
  - PSD: rode hulplagen achter het product worden weggelaten; CMYK -> RGB;
    langste zijde max. 4000 px.
  - Foto's die al (vrijwel) identiek bij het product staan worden overgeslagen.
  - Namen volgen de AKROH-structuur en effen achtergronden worden transparant
    (zie fotos_conventie.py).
  - Beelden die na omzetten nog rood zijn gaan naar _controleren/.

Elke wijziging komt in de Wijzigingslog ("catalogus-2026"); vooraf wordt een
back-up van pim.db gemaakt in backups/.
"""
import json
import os
import re
import shutil
import sys
import uuid
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime

from PIL import Image

import fotos_conventie as fc
import pim_common as pc

warnings.filterwarnings('ignore')
Image.MAX_IMAGE_PIXELS = None

STAGE = os.path.join(pc.EXPORT, 'catalogus_2026')
CACHE = os.path.join(STAGE, '_tmp')                       # omgezette bronbestanden
KLAAR = os.path.join(STAGE, '_klaar_om_te_koppelen')      # koppelplan van stap 1
REVIEW = os.path.join(STAGE, '_controleren')
BEELDBANK = os.path.join(STAGE, 'beeldbank')              # export van gekoppelde foto's
MANIFEST = os.path.join(STAGE, 'manifest.json')
RAPPORT = os.path.join(pc.RAPPORTEN, 'rapport_catalogus_fotos.txt')
DEFAULT_ROOT = 'T:/Catalogue/Catalogus 2026'
GEBRUIKER = 'catalogus-2026'
EXT = {'.psd', '.png', '.jpg', '.jpeg', '.tif', '.tiff'}
MAX_SIDE = 4000

# Bestanden zonder artikelnummer in de naam, handmatig gekoppeld
# (kettingen: omschrijving uit de oude website-database 2023).
HANDMATIG = {
    'Chain - Chain for goats.png': ['K07518'],                        # chain 03
    'Chain - Binding for Calves and Young Cattle.png': ['K07519'],    # chain 04
    'Chain - Chain with Biner.png': ['K07520'],                       # chain 05
    'Chain - Chain for Calves 4mm.png': ['K07521'],                   # chain 06
    'Chain - Chain for Cow 5mm.png': ['K07522'],                      # chain 07
    'Chain - Chain for Cow 6mm.png': ['K07523'],                      # chain 08
    'Chain - Chain for Cow 7mm.png': ['K07524'],                      # chain 09
    'Chain - Binding for Young Bulls.png': ['K07525'],                # chain 10
}

# Bestanden die verkeerd benoemd zijn in de catalogusmap: niet koppelen.
UITSLUITEN = {
    '399867-1.jpg',   # toont een karabijnhaak; 399867 = ovale gesp (K03867)
}


# ─────────────────────────── omzetten ───────────────────────────
def load_image(path):
    """Leest een bronbestand als RGBA; geeft (beeld, opmerking)."""
    note = ''
    if not path.lower().endswith('.psd'):
        im = fc.to_rgba(Image.open(path))
    else:
        from psd_tools import PSDImage
        psd = PSDImage.open(path)
        try:
            im = psd.topil() or psd.composite()
        except ValueError:
            # Gigantische PSD (bv. 25000 px): psd-tools wil te veel geheugen.
            # Pillow leest het samengevoegde beeld zuiniger.
            im = Image.open(path)
            im.load()
            note = 'groot bestand, samengevoegd beeld gebruikt'
            psd = None
        im = fc.to_rgba(im)
        if psd is not None and fc.has_red_background(im):
            red_ids = rode_lagen(psd)
            if red_ids:
                im = fc.to_rgba(psd.composite(layer_filter=lambda l: l.is_visible() and l.layer_id not in red_ids))
                note = f'{len(red_ids)} rode hulplaag/lagen verwijderd'
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return im, note


def rode_lagen(psd):
    """Zichtbare lagen die (vrijwel) volledig effen rood zijn."""
    W, H = psd.size
    ids = set()
    for layer in psd.descendants():
        if not layer.is_visible() or layer.is_group():
            continue
        x0, y0, x1, y1 = layer.bbox
        if (x1 - x0) * (y1 - y0) < 0.5 * W * H:
            continue
        try:
            lim = layer.topil() if layer.kind == 'pixel' else layer.composite()
        except Exception:
            continue
        if lim is not None and fc.red_fraction(fc.to_rgba(lim), ring_only=False) > 0.8:
            ids.add(layer.layer_id)
    return ids


def convert_job(src, out_path):
    """Draait in een apart proces."""
    try:
        im, note = load_image(src)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        im.save(out_path, 'WEBP', quality=90, method=4)
        return {'ok': True, 'red': fc.has_red_background(im), 'note': note, 'hash': fc.dhash(im)}
    except Exception as e:
        return {'ok': False, 'error': f'{type(e).__name__}: {e}'}


# ─────────────────────────── stap 1 ───────────────────────────
def match(name, prods, old2new):
    """Artikelnummers voor een bestandsnaam; geeft (codes, gevonden nummers)."""
    if name in UITSLUITEN:
        return set(), []
    if name in HANDMATIG:
        return set(HANDMATIG[name]), []
    new = re.findall(r'(?<![A-Z0-9])([A-Z]\d{5})(?!\d)', name)
    old = re.findall(r'(?<!\d)(\d{6})(?!\d)', name)
    codes = {c for c in new if c in prods} | {c for o in old for c in old2new.get(o, ())}
    return codes, old + new


def zoek_bronnen(root, prods, old2new):
    """Loopt de catalogusmap door; dubbele bestanden (naam + grootte) één keer."""
    seen, bronnen, onbekend, zonder = set(), [], defaultdict(list), []
    for d, _, fs in os.walk(root):
        for f in sorted(fs):
            if os.path.splitext(f)[1].lower() not in EXT:
                continue
            p = os.path.join(d, f)
            key = (f.lower(), os.path.getsize(p))
            if key in seen:
                continue
            seen.add(key)
            codes, nums = match(f, prods, old2new)
            if codes:
                bronnen.append((p, sorted(codes)))
            elif nums:
                onbekend[', '.join(sorted(set(nums)))].append(os.path.relpath(p, root))
            elif f.lower().endswith('.psd'):
                zonder.append(os.path.relpath(p, root))
    return bronnen, onbekend, zonder


def zet_om(bronnen):
    """Zet nog niet omgezette bronnen om (parallel); manifest = cache."""
    manifest = json.load(open(MANIFEST, encoding='utf-8')) if os.path.exists(MANIFEST) else {}
    todo = []
    for p, codes in bronnen:
        st = os.stat(p)
        key = f'{p}|{st.st_size}|{int(st.st_mtime)}'
        if manifest.get(key, {}).get('ok') is None:
            todo.append((key, p, os.path.join(CACHE, uuid.uuid4().hex[:12] + '.webp')))
    print(f'{len(bronnen)} beelden gekoppeld aan een product; {len(todo)} nog om te zetten.', flush=True)
    os.makedirs(STAGE, exist_ok=True)
    workers = max(1, min(3, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(convert_job, p, out): (key, p, out) for key, p, out in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            key, p, out = futs[fut]
            res = dict(fut.result(), src=p, tmp=out)
            manifest[key] = res
            state = ('FOUT ' + res['error']) if not res['ok'] else ('ROOD' if res['red'] else 'ok')
            print(f'[{i}/{len(todo)}] {os.path.basename(p)}: {state} {res.get("note", "")}', flush=True)
            if i % 10 == 0:
                json.dump(manifest, open(MANIFEST, 'w', encoding='utf-8'), indent=1)
    json.dump(manifest, open(MANIFEST, 'w', encoding='utf-8'), indent=1)
    # Alleen bronnen die nu gekoppeld worden (uitgesloten bestanden vallen af).
    actueel = dict(bronnen)
    return [dict(v, codes=actueel[v['src']]) for v in manifest.values() if v.get('src') in actueel]


def bestaande_fotos(db, codes):
    """Per product: [(hash, rood?)] van de foto's die al in het PIM staan."""
    out = defaultdict(list)
    q = f'SELECT product_code, filename FROM images WHERE product_code IN ({",".join("?" * len(codes))})'
    for code, fn in db.execute(q, codes):
        try:
            im = Image.open(os.path.join(pc.UPLOADS, fn))
            out[code].append((fc.dhash(im), fc.has_red_background(im)))
        except OSError:
            pass
    return out


def maak_plan(db, items):
    """Bepaalt per product welke nieuwe foto's gekoppeld worden; schrijft ze
    vrijstaand en met nette naam in KLAAR."""
    ok = [m for m in items if m.get('ok')]
    codes = sorted({c for m in ok for c in m['codes']})
    bestaand = bestaande_fotos(db, codes) if codes else {}
    for d in (KLAAR, REVIEW):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    bezet = defaultdict(set)
    for code, naam in db.execute('SELECT product_code, original_name FROM images'):
        bezet[code].add(naam)
    per_code = defaultdict(list)
    for m in sorted(ok, key=lambda m: os.path.basename(m['src']).lower()):
        for c in m['codes']:
            per_code[c].append(m)

    plan, dubbel, rood = [], [], []
    for c, ms in sorted(per_code.items()):
        heeft_rode = any(r for _, r in bestaand.get(c, []))
        # Rode bestaande foto's tellen niet als "al aanwezig".
        hashes = [h for h, r in bestaand.get(c, []) if not r]
        for m in ms:
            bron = os.path.basename(m['src'])
            if m['red']:
                rood.append((c, m['src']))
                shutil.copy2(m['tmp'], os.path.join(REVIEW, f'{c}-ROOD-{fc.slug(bron)}.webp'))
                continue
            if any(fc.hamming(m['hash'], h) <= 6 for h in hashes):
                dubbel.append((c, m['src']))
                continue
            hashes.append(m['hash'])
            im, vrij = fc.maak_vrijstaand(Image.open(m['tmp']))
            naam, toel = fc.nette_naam(db, c, bron, im, bezet[c])
            bezet[c].add(naam)
            im.save(os.path.join(KLAAR, naam), 'WEBP', quality=90, method=4)
            plan.append({'code': c, 'export': naam, 'src': m['src'], 'vrijstaand': vrij, 'variant': toel,
                         'hoofdfoto': heeft_rode and not any(p['code'] == c for p in plan)})
    json.dump(plan, open(os.path.join(KLAAR, 'koppelplan.json'), 'w', encoding='utf-8'), indent=1)
    zonder_foto = {c for c in codes if not bestaand.get(c)}
    return plan, dubbel, rood, zonder_foto


def schrijf_rapport(root, plan, dubbel, rood, zonder_foto, fouten, onbekend, zonder):
    def kop(t):
        return ['', '=' * 70, t, '=' * 70]
    nieuw = sorted({p['code'] for p in plan} & zonder_foto)
    R = ['AKROH PIM — Rapport catalogusfoto\'s', f'Gegenereerd: {pc.nu()}', f'Bron: {root}', '',
         f'Nieuwe foto\'s klaar om te koppelen: {len(plan)} (bij {len({p["code"] for p in plan})} producten)',
         f'  waarvan producten die nu nog GEEN foto hebben: {len(nieuw)}',
         f'Overgeslagen, staat al in PIM:      {len(dubbel)}',
         f'Rode achtergrond (niet gekoppeld): {len(rood)}  -> map _controleren',
         f'Fout bij omzetten:                  {len(fouten)}']
    R += kop('PRODUCTEN DIE NU VOOR HET EERST EEN FOTO KRIJGEN') + ([f'  {c}' for c in nieuw] or ['  (geen)'])
    R += kop('KOPPELPLAN') + [f'  {p["export"]:30} {p["vrijstaand"]:12.12} {p["variant"]:28.28} <- '
                              f'{os.path.relpath(p["src"], root)}' for p in plan]
    R += kop('RODE ACHTERGROND NA OMZETTEN (niet gekoppeld)') + (
        [f'  {c}  {os.path.relpath(s, root)}' for c, s in rood] or ['  (geen)'])
    R += kop('FOUTEN') + ([f'  {os.path.relpath(m["src"], root)}: {m["error"]}' for m in fouten] or ['  (geen)'])
    R += kop('ARTIKELNUMMER IN NAAM, MAAR NIET IN HET PIM') + (
        [f'  {k}: {", ".join(v)}' for k, v in sorted(onbekend.items())] or ['  (geen)'])
    R += kop('PSD ZONDER HERKENBAAR ARTIKELNUMMER (niet verwerkt)') + ([f'  {z}' for z in zonder] or ['  (geen)'])
    os.makedirs(pc.RAPPORTEN, exist_ok=True)
    open(RAPPORT, 'w', encoding='utf-8').write('\n'.join(R) + '\n')
    print('\n'.join(R[4:9]))
    print(f'Rapport: {RAPPORT}\nNog niets gekoppeld. Draai met --uitvoeren om te koppelen.')


def stap1(root):
    db = pc.connect()
    prods, old2new = pc.oud_naar_nieuw(db)
    bronnen, onbekend, zonder = zoek_bronnen(root, prods, old2new)
    items = zet_om(bronnen)
    plan, dubbel, rood, zonder_foto = maak_plan(db, items)
    fouten = [m for m in items if m.get('ok') is False]
    schrijf_rapport(root, plan, dubbel, rood, zonder_foto, fouten, onbekend, zonder)


# ─────────────────────────── stap 2 ───────────────────────────
def stap2():
    plan = json.load(open(os.path.join(KLAAR, 'koppelplan.json'), encoding='utf-8'))
    db = pc.connect()
    pc.backup_db()
    now = pc.nu()
    gedaan = 0
    for p in plan:
        if db.execute('SELECT 1 FROM images WHERE product_code = ? AND original_name = ?',
                      (p['code'], p['export'])).fetchone():
            continue
        fn = f'{p["code"]}_{uuid.uuid4().hex[:10]}.webp'
        shutil.copy2(os.path.join(KLAAR, p['export']), os.path.join(pc.UPLOADS, fn))
        lo, hi = db.execute('SELECT MIN(sort_order), MAX(sort_order) FROM images WHERE product_code = ?',
                            (p['code'],)).fetchone()
        sort = ((lo or 0) - 1) if p['hoofdfoto'] else ((hi or 0) + 1)
        db.execute('INSERT INTO images (product_code, filename, original_name, sort_order, uploaded_by, uploaded_at) '
                   'VALUES (?,?,?,?,?,?)', (p['code'], fn, p['export'], sort, GEBRUIKER, now))
        pc.log_audit(db, GEBRUIKER, 'foto toegevoegd', p['code'], 'Foto', '', p['export'], ts=now)
        gedaan += 1
    db.commit()
    print(f'{gedaan} foto\'s gekoppeld.')
    maak_beeldbank_export(db)


def maak_beeldbank_export(db):
    """Alle gekoppelde catalogusfoto's met nette naam in beeldbank/ + zip."""
    shutil.rmtree(BEELDBANK, ignore_errors=True)
    os.makedirs(BEELDBANK)
    rows = db.execute('SELECT filename, original_name FROM images WHERE uploaded_by = ? ORDER BY original_name',
                      (GEBRUIKER,)).fetchall()
    for fn, naam in rows:
        src = os.path.join(pc.UPLOADS, fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(BEELDBANK, naam))
    zipnaam = shutil.make_archive(os.path.join(STAGE, f'beeldbank_catalogus_2026_{datetime.now():%Y%m%d}'),
                                  'zip', BEELDBANK)
    print(f'Beeldbank-export: {len(rows)} foto\'s in {BEELDBANK}\nZip: {zipnaam}')


def vrijstaand_alle():
    """Maakt ALLE foto's in het PIM vrijstaand; originelen naar _voor_vrijstaand/."""
    db = pc.connect()
    bewaar = os.path.join(pc.EXPORT, '_voor_vrijstaand')
    os.makedirs(bewaar, exist_ok=True)
    now = pc.nu()
    tel, regels = defaultdict(int), []
    for code, fn, naam in db.execute('SELECT product_code, filename, original_name FROM images '
                                     'ORDER BY product_code').fetchall():
        pad = os.path.join(pc.UPLOADS, fn)
        if not os.path.exists(pad):
            continue
        if naam in fc.NIET_VRIJSTAAND:
            tel['uitgezonderd'] += 1
            continue
        im, status = fc.maak_vrijstaand(Image.open(pad))
        tel[status] += 1
        if status == 'vrijstaand gemaakt':
            if not os.path.exists(os.path.join(bewaar, fn)):
                shutil.copy2(pad, os.path.join(bewaar, fn))
            im.save(pad, 'WEBP', quality=90, method=4)
            pc.log_audit(db, 'vrijstaand', 'foto vrijstaand gemaakt', code, 'Foto', naam, naam, ts=now)
        if status != 'al vrijstaand':
            regels.append(f'  {naam:60} {status}')
    db.commit()
    open(os.path.join(pc.RAPPORTEN, 'rapport_vrijstaand.txt'), 'w', encoding='utf-8').write(
        f'AKROH PIM — Foto\'s vrijstaand maken\nGegenereerd: {now}\nOriginelen: {bewaar}\n'
        f'Resultaat: {dict(tel)}\n\n' + '\n'.join(regels) + '\n')
    print(dict(tel))


if __name__ == '__main__':
    if '--uitvoeren' in sys.argv:
        stap2()
    elif '--vrijstaand' in sys.argv:
        vrijstaand_alle()
    elif '--export' in sys.argv:
        maak_beeldbank_export(pc.connect())
    else:
        args = [a for a in sys.argv[1:] if not a.startswith('--')]
        stap1(args[0] if args else DEFAULT_ROOT)
