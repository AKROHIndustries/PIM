"""
AKROH PIM — gedeelde regels voor productfoto's
=============================================
1. Bestandsnamen volgens de AKROH-structuur
   artikelnummer - variant - type+volgnummer
     Webbing (Atelier):   B01081-C005A040-W001   (bandvariant C###A###)
     Kunststof (Spuitgiet): B02005-K504-S001     (kleurcode K###)
     Inkoop:              D06089-P001            (variant indien bekend)
2. Vrijstaand maken: effen achtergrond (wit/grijs/zwart) wordt transparant.
   Sfeer-/toepassingsfoto's (onrustige rand) en close-ups waarbij het product
   de rand raakt worden NIET aangepast.
3. Hulpfuncties: rode achtergrond herkennen, (bijna) dubbele foto's herkennen.
"""
import os
import re
from collections import Counter
from functools import lru_cache

import numpy as np
from PIL import Image
from scipy import ndimage

from pim_common import OUD_NAAR_K, ROOT

# Foto's die NIET vrijstaand gemaakt mogen worden (uitknippen gaat mis,
# bv. dunne onderdelen die wegvallen). Op naam zoals in het PIM.
NIET_VRIJSTAAND = {
    'G02155-K903-S001.webp',   # vliegenmepper: dunne steel valt weg
}

TYPE_LETTER = {'Atelier (webbing)': 'W', 'Spuitgiet': 'S', 'Inkoop': 'P'}

VARIANT_RE = re.compile(r'^[A-Z]\d{5}-((?:C\d{3}A\d{3})|K\d{3}|T\d{3})(?=-)')


@lru_cache(maxsize=1)
def kleur_hex():
    """K-code -> (r, g, b), uit de COLORMAP in static/app.js."""
    js = open(os.path.join(ROOT, 'static', 'app.js'), encoding='utf-8').read()
    blok = js[js.index('const COLORMAP'):]
    blok = blok[:blok.index('};')]
    out = {}
    for code, hx in re.findall(r'"(\d{3})":"#([0-9A-Fa-f]{6})"', blok):
        out['K' + code] = tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))
    return out


# ─────────────────────────── hulpfuncties beeld ───────────────────────────
def to_rgba(im):
    return im.convert('RGB').convert('RGBA') if im.mode == 'CMYK' else im.convert('RGBA')


def red_fraction(im, ring_only):
    """Aandeel effen rode pixels (alleen de rand, of het hele beeld)."""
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
    # Een achtergrond vult de hele rand; bij een vrijstaand product is een
    # rood product dat de rand raakt geen rode achtergrond.
    if ring_only and len(pts) < 0.8 * total:
        return 0.0
    return sum(1 for r, g, b, a in pts if r > 170 and g < 80 and b < 80) / len(pts)


def has_red_background(im):
    return red_fraction(im, ring_only=True) > 0.5


def dhash(im, size=8):
    """Vingerafdruk om (bijna) identieke foto's te herkennen."""
    bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
    bg.alpha_composite(im.convert('RGBA'))
    px = list(bg.convert('L').resize((size + 1, size), Image.LANCZOS).getdata())
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | (px[y * (size + 1) + x] > px[y * (size + 1) + x + 1])
    return bits


def hamming(a, b):
    return bin(a ^ b).count('1')


def slug(s):
    return re.sub(r'[^A-Za-z0-9]+', '_', os.path.splitext(s)[0]).strip('_')[:50]


# ─────────────────────────── vrijstaand maken ───────────────────────────
def maak_vrijstaand(im):
    """Geeft (beeld, status) terug. status: 'vrijstaand gemaakt', 'al vrijstaand',
    of een reden waarom het beeld ongewijzigd blijft."""
    a = np.asarray(im.convert('RGBA'))
    h, w = a.shape[:2]
    rand = np.zeros((h, w), bool)
    rand[:3, :] = rand[-3:, :] = rand[:, :3] = rand[:, -3:] = True
    if (a[..., 3][rand] < 250).mean() > 0.05:
        return im, 'al vrijstaand'

    rgb = a[..., :3].astype(np.int16)
    bg = np.median(rgb[rand], axis=0)
    dist = np.abs(rgb - bg).max(axis=2)
    if np.percentile(dist[rand], 90) > 20:
        return im, 'onrustige achtergrond (sfeerfoto), niet aangepast'

    T = 26
    near = dist < T
    lbl, n = ndimage.label(near)
    rand_lbl = np.unique(lbl[rand])
    bgmask = np.isin(lbl, rand_lbl[rand_lbl > 0])
    # Ingesloten achtergrond (bv. binnenkant van een ring): groot en vrijwel
    # exact de achtergrondkleur.
    if n:
        idx = np.arange(1, n + 1)
        sizes = ndimage.sum(near, lbl, idx)
        means = ndimage.mean(dist, lbl, idx)
        gaten = idx[(sizes > 0.008 * h * w) & (means < 5)]
        bgmask |= np.isin(lbl, gaten)
    fg = ~bgmask
    # Kleine losse spikkels weg.
    flbl, fn = ndimage.label(fg)
    if fn:
        fs = ndimage.sum(fg, flbl, np.arange(1, fn + 1))
        fg &= np.isin(flbl, np.arange(1, fn + 1)[fs >= 0.0005 * h * w])
    aandeel = fg.mean()
    if aandeel < 0.005:
        return im, 'geen product gevonden, niet aangepast'
    if fg[rand].mean() > 0.10:
        return im, 'product raakt de rand (close-up), niet aangepast'

    alpha = np.where(fg, 255, 0).astype(np.float32)
    # Zachte rand: in een smalle zone rond het product loopt alpha mee met
    # het verschil met de achtergrond.
    zone = ndimage.binary_dilation(fg, iterations=2) & ~ndimage.binary_erosion(fg, iterations=1)
    zacht = np.clip((dist - 4) / (T - 4), 0, 1) * 255
    alpha[zone] = np.maximum(np.where(fg[zone], zacht[zone], 0), np.where(fg[zone], 128, 0))
    out = a.copy()
    out[..., 3] = np.minimum(a[..., 3], alpha.astype(np.uint8))
    return Image.fromarray(out, 'RGBA'), 'vrijstaand gemaakt'


# ─────────────────────────── naamgeving ───────────────────────────
def kleur_op_foto(im, kandidaten, hexmap):
    """Kiest uit de kandidaat-K-codes de kleur die het meest op de foto staat."""
    kand = [k for k in kandidaten if k in hexmap]
    if not kand:
        return None
    t = im.convert('RGBA').copy()
    t.thumbnail((200, 200))
    a = np.asarray(t).reshape(-1, 4)
    px = a[a[:, 3] > 200][:, :3].astype(np.int16)
    if len(px) < 50:
        return None
    score = {k: int((np.abs(px - np.array(hexmap[k])).max(axis=1) < 45).sum()) for k in kand}
    beste = max(score, key=score.get)
    return beste if score[beste] > 0.05 * len(px) else None


def bepaal_variant(code, soort, kleurcodes, bronnaam, im, bestaande_varianten, hexmap):
    """Geeft (variant of '', toelichting)."""
    codes = [k.strip() for k in (kleurcodes or '').split(',') if k.strip()]
    if soort == 'Atelier (webbing)':
        c_naam = re.findall(r'(?<![A-Z0-9])C(\d{3})(?!\d)', bronnaam)
        ca = [v for v in bestaande_varianten if v.startswith('C')]
        a_codes = Counter(v[4:] for v in ca)
        if c_naam:
            c = 'C' + c_naam[0]
            a_code = next((v[4:] for v in ca if v.startswith(c)), a_codes.most_common(1)[0][0] if a_codes else None)
            return (c + a_code, 'C uit bestandsnaam') if a_code else (c, 'LET OP: A-code onbekend')
        if ca:
            return Counter(ca).most_common(1)[0][0], 'van bestaande foto\'s'
        cs = [k for k in codes if k.startswith('C')]
        if len(cs) == 1:
            return cs[0], 'LET OP: A-code onbekend'
        return '', 'LET OP: bandvariant onbekend'
    # Kunststof / inkoop: K-kleur
    k_naam = re.findall(r'(?<![A-Z0-9])K(\d{3})(?!\d)', bronnaam)
    if k_naam:
        return 'K' + k_naam[0], 'uit bestandsnaam'
    p_naam = [int(x) for x in re.findall(r'(?<![A-Z0-9])P(\d{3})(?!\d)', bronnaam)]
    if p_naam and p_naam[0] in OUD_NAAR_K:
        return OUD_NAAR_K[p_naam[0]], 'oude kleur uit bestandsnaam'
    bestaand = [v for v in bestaande_varianten if v.startswith(('K', 'T'))]
    if soort != 'Spuitgiet':
        if len(set(bestaand)) == 1:
            return bestaand[0], 'van bestaande foto\'s'
        return '', ''
    ks = [k for k in codes if k.startswith('K')]
    if len(ks) == 1:
        return ks[0], 'enige kleurcode'
    kandidaten = sorted(set(ks) | {v for v in bestaand if v.startswith('K')})
    gekozen = kleur_op_foto(im, kandidaten, hexmap)
    if gekozen:
        return gekozen, 'kleur herkend op foto'
    if len(set(bestaand)) == 1:
        return bestaand[0], 'van bestaande foto\'s'
    return '', 'LET OP: kleur onbekend'


def volgende_naam(code, variant, letter, bezette_namen):
    """Eerstvolgende vrije naam CODE[-VARIANT]-L###.webp."""
    prefix = f'{code}-{variant}-' if variant else f'{code}-'
    hoogste = 0
    for n in bezette_namen:
        if n.startswith(prefix + letter):
            m = re.match(re.escape(prefix + letter) + r'(\d{3})', n)
            if m:
                hoogste = max(hoogste, int(m.group(1)))
    return f'{prefix}{letter}{hoogste + 1:03d}.webp'


def nette_naam(db, code, bronnaam, im, bezette_namen):
    """Naam volgens de AKROH-structuur; geeft (naam, toelichting)."""
    soort, kleuren = db.execute('SELECT productsoort, beschikbare_kleurcodes FROM products '
                                'WHERE artikelnummer = ?', (code,)).fetchone()
    varianten = [m.group(1) for n in bezette_namen if (m := VARIANT_RE.match(n))]
    variant, toel = bepaal_variant(code, soort, kleuren, bronnaam, im, varianten, kleur_hex())
    return volgende_naam(code, variant, TYPE_LETTER.get(soort, 'S'), bezette_namen), toel
