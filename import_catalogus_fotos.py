"""
AKROH PIM — Catalogusfoto's (PSD/PNG/JPG) omzetten naar WebP en koppelen
=======================================================================
Stap 1 (standaard): zoekt in de catalogusmap alle beelden waarvan de
bestandsnaam een artikelnummer bevat (oud 399xxx of nieuw B01234), of die in
HANDMATIG hieronder staan, en zet ze om naar WebP in
    export_beeldbank/catalogus_2026/
Er wordt dan nog NIETS in het PIM gewijzigd. Bekijk het rapport en de map.

Stap 2:  python import_catalogus_fotos.py --uitvoeren
koppelt de omgezette foto's aan de producten (back-up van pim.db vooraf,
elke koppeling in de Wijzigingslog als "catalogus-2026").

Wat het script doet bij het omzetten:
  - PSD: rode hulplagen (effen rood vlak achter het product) worden weggelaten;
    het product blijft vrijstaand (transparant).
  - CMYK wordt omgezet naar RGB.
  - Langste zijde maximaal 4000 px.
  - Foto's die al (vrijwel) identiek bij het product in het PIM staan worden
    overgeslagen.
  - Beelden die na omzetten nog een rode achtergrond hebben gaan naar
    export_beeldbank/catalogus_2026/_controleren/ en worden niet gekoppeld.
  - Heeft een product nu een foto met rode achtergrond, dan wordt de nieuwe
    schone foto de hoofdfoto (de rode blijft staan; zie rapport).

Gebruik:
    python import_catalogus_fotos.py ["T:/Catalogue/Catalogus 2026"]
    python import_catalogus_fotos.py --uitvoeren
    python import_catalogus_fotos.py --export      # alleen beeldbank-export opnieuw maken
    python import_catalogus_fotos.py --bijwerken   # gekoppelde catalogusfoto's vrijstaand maken + hernoemen
    python import_catalogus_fotos.py --vrijstaand  # ALLE foto's in het PIM vrijstaand maken

Namen volgen de AKROH-structuur (artikelnummer-variant-type+nummer), zie
fotos_conventie.py; effen achtergronden worden transparant gemaakt.
"""
import json
import os
import re
import shutil
import sqlite3
import sys
import uuid
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime

from PIL import Image

import fotos_conventie as fc

warnings.filterwarnings('ignore')
Image.MAX_IMAGE_PIXELS = None

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'pim.db')
UPLOADS = os.path.join(BASE, 'uploads')
OMNUMMERING = os.path.join(BASE, 'bronnen', 'Omnummering artikelen tbv Timeline 07-26 .xlsx')
STAGE = os.path.join(BASE, 'export_beeldbank', 'catalogus_2026')
KLAAR = os.path.join(STAGE, '_klaar_om_te_koppelen')   # werkmap van stap 1
REVIEW = os.path.join(STAGE, '_controleren')
BEELDBANK = os.path.join(STAGE, 'beeldbank')             # export van alle gekoppelde catalogusfoto's
MANIFEST = os.path.join(STAGE, 'manifest.json')
RAPPORT = os.path.join(BASE, 'rapporten', 'rapport_catalogus_fotos.txt')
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


# ─────────────────────────── beeldbewerking ───────────────────────────
def _red_fraction(im, ring_only):
    im = im.convert('RGBA')
    im.thumbnail((96, 96))
    w, h = im.size
    px = im.load()
    pts = [px[x, y] for x in range(w) for y in range(h)
           if not ring_only or (x < 4 or y < 4 or x >= w - 4 or y >= h - 4)]
    total = len(pts)
    pts = [p for p in pts if p[3] > 200]
    if len(pts) < 20:
        return 0.0
    # Een achtergrond vult de hele rand; bij een vrijstaand product (transparante
    # rand) is een rood product dat de rand raakt geen rode achtergrond.
    if ring_only and len(pts) < 0.8 * total:
        return 0.0
    return sum(1 for r, g, b, a in pts if r > 170 and g < 80 and b < 80) / len(pts)


def has_red_background(im):
    return _red_fraction(im, ring_only=True) > 0.5


def to_rgba(im):
    if im.mode == 'CMYK':
        im = im.convert('RGB')
    if im.mode != 'RGBA':
        im = im.convert('RGBA')
    return im


def load_image(path):
    """Geeft (RGBA-beeld, opmerking) terug."""
    note = ''
    if path.lower().endswith('.psd'):
        from psd_tools import PSDImage
        psd = PSDImage.open(path)
        try:
            im = psd.topil()
            if im is None:
                im = psd.composite()
        except ValueError:
            # Gigantische PSD (bv. 25000 px): psd-tools wil te veel geheugen.
            # Pillow leest het samengevoegde beeld zuiniger; daarna verkleinen.
            im = Image.open(path)
            im.load()
            im = to_rgba(im)
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
            note = 'groot bestand, samengevoegd beeld gebruikt'
            if has_red_background(im):
                note += ' (rode achtergrond, lagen niet te scheiden)'
            return im, note
        im = to_rgba(im)
        if has_red_background(im):
            # Zoek effen rode lagen en laat die weg.
            red_ids = set()
            W, H = psd.size
            for layer in psd.descendants():
                if not layer.is_visible() or layer.is_group():
                    continue
                x0, y0, x1, y1 = layer.bbox
                if (x1 - x0) * (y1 - y0) < 0.5 * W * H:
                    continue
                try:
                    lim = layer.topil() if layer.kind == 'pixel' else layer.composite()
                except Exception:
                    lim = None
                if lim is not None and _red_fraction(to_rgba(lim), ring_only=False) > 0.8:
                    red_ids.add(layer.layer_id)
            if red_ids:
                im = to_rgba(psd.composite(layer_filter=lambda l: l.is_visible() and l.layer_id not in red_ids))
                note = f'{len(red_ids)} rode hulplaag/lagen verwijderd'
    else:
        im = to_rgba(Image.open(path))
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return im, note


def dhash(im, size=8):
    bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
    bg.alpha_composite(im.convert('RGBA'))
    g = bg.convert('L').resize((size + 1, size), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | (px[y * (size + 1) + x] > px[y * (size + 1) + x + 1])
    return bits


def hamming(a, b):
    return bin(a ^ b).count('1')


def slug(s):
    return re.sub(r'[^A-Za-z0-9]+', '_', s).strip('_')[:50]


def convert_job(src, out_path):
    """Draait in een apart proces."""
    try:
        im, note = load_image(src)
        red = has_red_background(im)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        im.save(out_path, 'WEBP', quality=90, method=4)
        return {'ok': True, 'red': red, 'note': note, 'hash': dhash(im), 'size': im.size}
    except Exception as e:
        return {'ok': False, 'error': f'{type(e).__name__}: {e}'}


# ─────────────────────────── koppelen ───────────────────────────
def load_mapping(db):
    import openpyxl
    prods = {r[0]: (r[1] or '').strip() for r in db.execute('SELECT artikelnummer, oud_artikelnummer FROM products')}
    old2new = defaultdict(set)
    for c, o in prods.items():
        if o:
            old2new[o].add(c)
    if os.path.exists(OMNUMMERING):
        ws = openpyxl.load_workbook(OMNUMMERING, read_only=True, data_only=True)['Artikelbestand ']
        for r in list(ws.iter_rows(values_only=True))[1:]:
            if r[0] in prods and r[10]:
                old2new[str(r[10]).strip()].add(r[0])
    return prods, old2new


def match(name, prods, old2new):
    if name in UITSLUITEN:
        return set(), []
    if name in HANDMATIG:
        return set(HANDMATIG[name]), []
    new = re.findall(r'(?<![A-Z0-9])([A-Z]\d{5})(?!\d)', name)
    old = re.findall(r'(?<!\d)(\d{6})(?!\d)', name)
    codes = {c for c in new if c in prods} | {c for o in old for c in old2new.get(o, ())}
    return codes, old + new


def stap1(root):
    db = sqlite3.connect(DB)
    prods, old2new = load_mapping(db)

    # Verzamel bronbestanden; dubbele (zelfde naam + grootte) maar één keer.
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

    manifest = json.load(open(MANIFEST, encoding='utf-8')) if os.path.exists(MANIFEST) else {}
    todo = []
    for p, codes in bronnen:
        st = os.stat(p)
        key = f'{p}|{st.st_size}|{int(st.st_mtime)}'
        if key in manifest and manifest[key].get('ok') is not None:
            continue
        out = os.path.join(STAGE, '_tmp', uuid.uuid4().hex[:12] + '.webp')
        todo.append((key, p, codes, out))

    print(f'{len(bronnen)} beelden gekoppeld aan een product; {len(todo)} nog om te zetten '
          f'({len(bronnen) - len(todo)} al eerder gedaan).', flush=True)
    workers = max(1, min(3, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(convert_job, p, out): (key, p, codes, out) for key, p, codes, out in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            key, p, codes, out = futs[fut]
            res = fut.result()
            res.update({'src': p, 'codes': codes, 'tmp': out})
            manifest[key] = res
            state = 'FOUT ' + res['error'] if not res['ok'] else ('ROOD' if res['red'] else 'ok') + (f' ({res["note"]})' if res.get('note') else '')
            print(f'[{i}/{len(todo)}] {os.path.basename(p)} -> {",".join(codes)}: {state}', flush=True)
            if i % 10 == 0:
                json.dump(manifest, open(MANIFEST, 'w', encoding='utf-8'), indent=1)
    os.makedirs(STAGE, exist_ok=True)
    json.dump(manifest, open(MANIFEST, 'w', encoding='utf-8'), indent=1)

    # Alleen bestanden die nu (nog) gekoppeld worden; uitgesloten of hernoemde
    # bestanden uit eerdere runs blijven buiten het plan.
    actueel = {p: codes for p, codes in bronnen}
    huidig = {k: dict(v, codes=actueel[v['src']]) for k, v in manifest.items() if v.get('src') in actueel}
    plan_en_rapport(db, huidig, onbekend, zonder, root)


_HEX = None


def nette_naam(db, code, bronnaam, im, bezette_namen):
    """Naam volgens de AKROH-structuur (zie fotos_conventie.py)."""
    global _HEX
    if _HEX is None:
        _HEX = fc.kleur_hex()
    soort, kleuren = db.execute('SELECT productsoort, beschikbare_kleurcodes FROM products WHERE artikelnummer = ?',
                                (code,)).fetchone()
    varianten = [m.group(1) for n in bezette_namen if (m := fc.VARIANT_RE.match(n))]
    variant, toel = fc.bepaal_variant(code, soort, kleuren, bronnaam, im, varianten, _HEX)
    letter = fc.TYPE_LETTER.get(soort, 'S')
    return fc.volgende_naam(code, variant, letter, bezette_namen), toel


def bijwerken():
    """Eenmalig voor al gekoppelde catalogusfoto's: vrijstaand maken en
    hernoemen volgens de AKROH-structuur; daarna de beeldbank-export opnieuw."""
    db = sqlite3.connect(DB)
    backup = DB.replace('.db', f'_backup_{datetime.now():%Y%m%d_%H%M%S}.db')
    shutil.copy2(DB, backup)
    print(f'Back-up: {backup}')
    origineel = os.path.join(STAGE, '_voor_bijwerken')
    os.makedirs(origineel, exist_ok=True)
    now = datetime.now().isoformat(timespec='seconds')
    rows = db.execute('SELECT id, product_code, filename, original_name FROM images WHERE uploaded_by = ? '
                      'ORDER BY product_code, original_name', (GEBRUIKER,)).fetchall()
    bezet = defaultdict(set)
    for code, naam in db.execute('SELECT product_code, original_name FROM images WHERE uploaded_by != ?', (GEBRUIKER,)):
        bezet[code].add(naam)
    regels = []
    for img_id, code, fn, oud in rows:
        pad = os.path.join(UPLOADS, fn)
        im, vrij = fc.maak_vrijstaand(Image.open(pad)) if oud not in fc.NIET_VRIJSTAAND else (Image.open(pad), 'uitgezonderd')
        if vrij == 'vrijstaand gemaakt':
            if not os.path.exists(os.path.join(origineel, fn)):
                shutil.copy2(pad, os.path.join(origineel, fn))
            im.save(pad, 'WEBP', quality=90, method=4)
        bron = re.sub(r'^[A-Z]\d{5}-CAT\d{2}-', '', oud)
        naam, toel = nette_naam(db, code, bron, im, bezet[code])
        bezet[code].add(naam)
        db.execute('UPDATE images SET original_name = ? WHERE id = ?', (naam, img_id))
        db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                   'VALUES (?,?,?,?,?,?,?)', (now, GEBRUIKER, 'foto hernoemd', code, 'Foto', oud, naam))
        regels.append(f'  {oud:60} -> {naam:28} {vrij}; {toel}')
    db.commit()
    open(os.path.join(BASE, 'rapporten', 'rapport_catalogus_fotos_bijgewerkt.txt'), 'w', encoding='utf-8').write(
        'AKROH PIM — Catalogusfoto\'s hernoemd en vrijstaand gemaakt\n'
        f'Gegenereerd: {now}\nOriginelen van aangepaste foto\'s: {origineel}\n\n' + '\n'.join(regels) + '\n')
    print(f'{len(rows)} foto\'s bijgewerkt; rapport: rapporten/rapport_catalogus_fotos_bijgewerkt.txt')
    maak_beeldbank_export(db)


def vrijstaand_alle():
    """Maakt ALLE foto's in het PIM vrijstaand (niet alleen catalogusfoto's).
    Originelen worden bewaard in export_beeldbank/_voor_vrijstaand/."""
    db = sqlite3.connect(DB)
    bewaar = os.path.join(BASE, 'export_beeldbank', '_voor_vrijstaand')
    os.makedirs(bewaar, exist_ok=True)
    now = datetime.now().isoformat(timespec='seconds')
    tel, regels = defaultdict(int), []
    for code, fn, naam in db.execute('SELECT product_code, filename, original_name FROM images ORDER BY product_code').fetchall():
        pad = os.path.join(UPLOADS, fn)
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
            db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                       'VALUES (?,?,?,?,?,?,?)', (now, 'vrijstaand', 'foto vrijstaand gemaakt', code, 'Foto', naam, naam))
        if status != 'al vrijstaand':
            regels.append(f'  {naam:60} {status}')
    db.commit()
    open(os.path.join(BASE, 'rapporten', 'rapport_vrijstaand.txt'), 'w', encoding='utf-8').write(
        f'AKROH PIM — Foto\'s vrijstaand maken\nGegenereerd: {now}\nOriginelen: {bewaar}\n'
        f'Resultaat: {dict(tel)}\n\n' + '\n'.join(regels) + '\n')
    print(dict(tel))


def bestaande_hashes(db, codes):
    out = defaultdict(list)
    for code, fn in db.execute(f'SELECT product_code, filename FROM images WHERE product_code IN ({",".join("?" * len(codes))})', codes):
        try:
            im = Image.open(os.path.join(UPLOADS, fn))
            out[code].append((fn, dhash(im), has_red_background(im)))
        except Exception:
            pass
    return out


def plan_en_rapport(db, manifest, onbekend, zonder, root):
    """Bepaalt per product welke nieuwe foto's gekoppeld worden en schrijft
    ze met nette namen in de exportmap."""
    ok = [m for m in manifest.values() if m.get('ok')]
    codes = sorted({c for m in ok for c in m['codes']})
    bestaand = bestaande_hashes(db, codes) if codes else {}
    zonder_foto_voor = {c for c in codes if not bestaand.get(c)}

    # Schoon de exportmap (behalve manifest en _tmp) en bouw opnieuw op.
    shutil.rmtree(KLAAR, ignore_errors=True)
    os.makedirs(KLAAR, exist_ok=True)
    shutil.rmtree(REVIEW, ignore_errors=True)
    os.makedirs(REVIEW, exist_ok=True)

    plan, dubbel, rood = [], [], []
    bezet = defaultdict(set)
    for code, naam in db.execute('SELECT product_code, original_name FROM images'):
        bezet[code].add(naam)
    per_code = defaultdict(list)
    for m in sorted(ok, key=lambda m: os.path.basename(m['src']).lower()):
        for c in m['codes']:
            per_code[c].append(m)
    for c, ms in sorted(per_code.items()):
        # Rode bestaande foto's tellen niet als "al aanwezig": de schone versie moet erbij.
        hashes = [h for _, h, r in bestaand.get(c, []) if not r]
        n = 0
        for m in ms:
            stem = os.path.splitext(os.path.basename(m['src']))[0]
            if m['red']:
                rood.append((c, m['src']))
                shutil.copy2(m['tmp'], os.path.join(REVIEW, f'{c}-ROOD-{slug(stem)}.webp'))
                continue
            if any(hamming(m['hash'], h) <= 6 for h in hashes):
                dubbel.append((c, m['src']))
                continue
            hashes.append(m['hash'])
            n += 1
            im, vrij = fc.maak_vrijstaand(Image.open(m['tmp']))
            naam, toel = nette_naam(db, c, os.path.basename(m['src']), im, bezet[c])
            bezet[c].add(naam)
            im.save(os.path.join(KLAAR, naam), 'WEBP', quality=90, method=4)
            plan.append({'code': c, 'export': naam, 'src': m['src'], 'vrijstaand': vrij, 'variant': toel,
                         'hoofdfoto': any(r for _, _, r in bestaand.get(c, [])) and n == 1})
    json.dump(plan, open(os.path.join(KLAAR, 'koppelplan.json'), 'w', encoding='utf-8'), indent=1)

    fouten = [m for m in manifest.values() if m.get('ok') is False]
    nieuw_met_foto = sorted({p['code'] for p in plan} & zonder_foto_voor)
    rode_bestaande = sorted((c, fn) for c, lst in bestaand.items() for fn, _, r in lst if r)
    R = ['AKROH PIM — Rapport catalogusfoto\'s (Catalogus 2026)',
         f'Gegenereerd: {datetime.now().isoformat(timespec="seconds")}', f'Bron: {root}', '',
         f'Nieuwe foto\'s klaar om te koppelen: {len(plan)} (bij {len({p["code"] for p in plan})} producten)',
         f'  waarvan producten die nu nog GEEN foto hebben: {len(nieuw_met_foto)}',
         f'Overgeslagen, staat al in PIM:      {len(dubbel)}',
         f'Rode achtergrond (niet gekoppeld): {len(rood)}  -> map _controleren',
         f'Fout bij omzetten:                  {len(fouten)}', '',
         '=' * 70, 'PRODUCTEN DIE NU VOOR HET EERST EEN FOTO KRIJGEN', '=' * 70]
    R += [f'  {c}' for c in nieuw_met_foto] or ['  (geen)']
    R += ['', '=' * 70, 'BESTAANDE PIM-FOTO\'S MET RODE ACHTERGROND', '=' * 70]
    R += [f'  {c}  {fn}' + ('   -> schone catalogusfoto wordt hoofdfoto' if any(p['code'] == c and p['hoofdfoto'] for p in plan) else '')
          for c, fn in rode_bestaande] or ['  (geen)']
    R += ['', '=' * 70, 'KOPPELPLAN', '=' * 70]
    R += [f'  {p["code"]}  {p["export"]}   <- {os.path.relpath(p["src"], root)}' for p in plan]
    R += ['', '=' * 70, 'RODE ACHTERGROND NA OMZETTEN (niet gekoppeld)', '=' * 70]
    R += [f'  {c}  {os.path.relpath(s, root)}' for c, s in rood] or ['  (geen)']
    R += ['', '=' * 70, 'FOUTEN', '=' * 70]
    R += [f'  {os.path.relpath(m["src"], root)}: {m["error"]}' for m in fouten] or ['  (geen)']
    R += ['', '=' * 70, 'ARTIKELNUMMER IN NAAM, MAAR NIET IN HET PIM', '=' * 70]
    R += [f'  {k}: {", ".join(v)}' for k, v in sorted(onbekend.items())] or ['  (geen)']
    R += ['', '=' * 70, 'PSD ZONDER HERKENBAAR ARTIKELNUMMER (niet verwerkt)', '=' * 70]
    R += [f'  {z}' for z in zonder] or ['  (geen)']
    os.makedirs(os.path.dirname(RAPPORT), exist_ok=True)
    open(RAPPORT, 'w', encoding='utf-8').write('\n'.join(R) + '\n')
    print('\n'.join(R[4:10]))
    print(f'Klaar om te koppelen: {KLAAR}\nRapport: {RAPPORT}')
    print('Nog niets gekoppeld. Draai met --uitvoeren om te koppelen.')


def stap2():
    plan = json.load(open(os.path.join(KLAAR, 'koppelplan.json'), encoding='utf-8'))
    db = sqlite3.connect(DB)
    backup = DB.replace('.db', f'_backup_{datetime.now():%Y%m%d_%H%M%S}.db')
    shutil.copy2(DB, backup)
    print(f'Back-up: {backup}')
    now = datetime.now().isoformat(timespec='seconds')
    gedaan = 0
    for p in plan:
        if db.execute('SELECT 1 FROM images WHERE product_code = ? AND original_name = ?',
                      (p['code'], p['export'])).fetchone():
            continue
        fn = f'{p["code"]}_{uuid.uuid4().hex[:10]}.webp'
        shutil.copy2(os.path.join(KLAAR, p['export']), os.path.join(UPLOADS, fn))
        lo, hi = db.execute('SELECT MIN(sort_order), MAX(sort_order) FROM images WHERE product_code = ?',
                            (p['code'],)).fetchone()
        sort = ((lo or 0) - 1) if p['hoofdfoto'] else ((hi or 0) + 1)
        db.execute('INSERT INTO images (product_code, filename, original_name, sort_order, uploaded_by, uploaded_at) '
                   'VALUES (?,?,?,?,?,?)', (p['code'], fn, p['export'], sort, GEBRUIKER, now))
        db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                   'VALUES (?,?,?,?,?,?,?)', (now, GEBRUIKER, 'foto toegevoegd', p['code'], 'Foto', '', p['export']))
        gedaan += 1
    db.commit()
    print(f'{gedaan} foto\'s gekoppeld.')
    maak_beeldbank_export(db)


def maak_beeldbank_export(db):
    """Zet alle catalogusfoto's die in het PIM gekoppeld zijn in de map
    beeldbank/ (met nette namen) en maakt er een zip van."""
    shutil.rmtree(BEELDBANK, ignore_errors=True)
    os.makedirs(BEELDBANK)
    rows = db.execute('SELECT filename, original_name FROM images WHERE uploaded_by = ? ORDER BY original_name',
                      (GEBRUIKER,)).fetchall()
    for fn, naam in rows:
        src = os.path.join(UPLOADS, fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(BEELDBANK, naam))
    zipnaam = shutil.make_archive(os.path.join(STAGE, f'beeldbank_catalogus_2026_{datetime.now():%Y%m%d}'),
                                  'zip', BEELDBANK)
    print(f'Beeldbank-export: {len(rows)} foto\'s in {BEELDBANK}\nZip: {zipnaam}')


if __name__ == '__main__':
    if '--uitvoeren' in sys.argv:
        stap2()
    elif '--vrijstaand' in sys.argv:
        vrijstaand_alle()
    elif '--bijwerken' in sys.argv:
        bijwerken()
    elif '--export' in sys.argv:
        maak_beeldbank_export(sqlite3.connect(DB))
    else:
        args = [a for a in sys.argv[1:] if not a.startswith('--')]
        stap1(args[0] if args else DEFAULT_ROOT)
