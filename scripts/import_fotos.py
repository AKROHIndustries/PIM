"""
AKROH PIM — Foto's importeren
=============================
Koppelt afbeeldingen automatisch aan producten op basis van het artikelnummer
in de bestandsnaam (bv. "B01081-C005A040-01-....webp" -> product B01081).

Gebruik:
    python import_fotos.py <pad-naar-map-of-zip>

Voorbeelden:
    python import_fotos.py ./nieuwe_fotos.zip
    python import_fotos.py ./nieuwe_fotos/

Wat het doet:
  - leest alle .webp/.jpg/.png/.jpeg bestanden
  - haalt het artikelnummer uit het begin van de bestandsnaam
  - kopieert de foto naar uploads/ en registreert die in de database
  - sorteert op het volgnummer (01, 02, ..) zodat foto 01 de hoofdfoto wordt
  - slaat foto's over die al gekoppeld zijn (zelfde originele bestandsnaam)
  - foto's van artikelnummers die niet in de PIM staan worden overgeslagen
    (en aan het eind getoond, zodat je ze later kunt toevoegen)
"""

import os
import sys
import re
import shutil
import zipfile
import sqlite3
import uuid
import tempfile
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # de PIM-map
DB_PATH = os.path.join(BASE, 'pim.db')
UPLOAD_DIR = os.path.join(BASE, 'uploads')
ALLOWED = {'.webp', '.jpg', '.jpeg', '.png', '.gif'}

CODE_RE = re.compile(r'^([A-Z]\d{5})')
# Volgnummer: een groep van 1-3 cijfers die ofwel gevolgd wordt door
# "-<letter>" (bv. -09-Silage) of het einde van de naam (bv. G01440-01).
# Zo wordt een maat als "L100" of kleur "K903" niet als volgnummer gezien.
SEQ_RE = re.compile(r'-(\d{1,3})(?=-[A-Za-z]|$)')


def collect_files(source):
    """Verzamel (originele_naam, tijdelijk_pad) uit een map of zip."""
    tmpdir = None
    files = []
    if source.lower().endswith('.zip'):
        tmpdir = tempfile.mkdtemp(prefix='akroh_fotos_')
        with zipfile.ZipFile(source) as z:
            for name in z.namelist():
                base = os.path.basename(name)
                if not base or os.path.splitext(base)[1].lower() not in ALLOWED:
                    continue
                target = os.path.join(tmpdir, base)
                with z.open(name) as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                files.append((base, target))
    else:
        for root, _, filenames in os.walk(source):
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() in ALLOWED:
                    files.append((fn, os.path.join(root, fn)))
    return files, tmpdir


def seq_of(name):
    # Bestandsnaam zonder extensie; pak het laatste volgnummer voor de beschrijving.
    stem = os.path.splitext(name)[0]
    seqs = SEQ_RE.findall(stem)
    return int(seqs[-1]) if seqs else 1


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    source = sys.argv[1]
    if not os.path.exists(source):
        print(f"Bron niet gevonden: {source}")
        sys.exit(1)
    if not os.path.exists(DB_PATH):
        print("pim.db bestaat nog niet. Start eerst de applicatie (python app.py) zodat de database wordt aangemaakt.")
        sys.exit(1)

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row

    valid_codes = {r['artikelnummer'] for r in db.execute('SELECT artikelnummer FROM products')}
    already = {r['original_name'] for r in db.execute('SELECT original_name FROM images')}

    files, tmpdir = collect_files(source)
    # sorteer zodat volgnummer 01 als eerste (hoofdfoto) binnenkomt
    files.sort(key=lambda t: (t[0][:6], seq_of(t[0])))

    linked = skipped_dup = 0
    unmatched = {}
    now = datetime.now().isoformat(timespec='seconds')

    for orig_name, path in files:
        m = CODE_RE.match(orig_name)
        if not m:
            unmatched.setdefault('(geen artikelnummer)', []).append(orig_name)
            continue
        code = m.group(1)
        if code not in valid_codes:
            unmatched.setdefault(code, []).append(orig_name)
            continue
        if orig_name in already:
            skipped_dup += 1
            continue
        ext = os.path.splitext(orig_name)[1].lower()
        safe = re.sub(r'[^A-Za-z0-9_-]', '_', code)
        fname = f'{safe}_{uuid.uuid4().hex[:10]}{ext}'
        shutil.copy2(path, os.path.join(UPLOAD_DIR, fname))
        # sort_order op basis van volgnummer
        db.execute(
            'INSERT INTO images (product_code, filename, original_name, sort_order, uploaded_by, uploaded_at) '
            'VALUES (?,?,?,?,?,?)',
            (code, fname, orig_name, seq_of(orig_name), 'foto-import', now))
        linked += 1

    db.execute('INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)',
               (now, 'foto-import', f'{linked} foto(s) geimporteerd', None))
    db.commit()
    db.close()
    if tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print(f"\n  Gekoppeld:            {linked} foto's")
    print(f"  Overgeslagen (dubbel): {skipped_dup}")
    if unmatched:
        total_un = sum(len(v) for v in unmatched.values())
        print(f"  Niet gekoppeld:        {total_un} foto's van {len(unmatched)} artikelnummers die (nog) niet in de PIM staan:")
        for code in sorted(unmatched)[:40]:
            print(f"     {code}  ({len(unmatched[code])} foto's)")
        if len(unmatched) > 40:
            print(f"     ... en nog {len(unmatched)-40} andere")
        print("\n  Tip: voeg deze producten eerst toe in het PIM, draai daarna dit script opnieuw.")
    print()


if __name__ == '__main__':
    main()
