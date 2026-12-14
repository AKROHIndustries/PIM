"""
Verrijk het PIM met data uit de oude website-database (CSV, nov. 2023).

Vult ALLEEN lege velden; bestaande PIM-waarden worden nooit overschreven.
  - Per doos        <- "Verpakkings hoeveelheid"
  - Maatvoering     <- "Afmetingen / Lengte / Maten"  (alleen als het product
                       nog geen enkele maat heeft)
  - Beschikbare kleurcodes <- "Kleurcode", omgezet:
        P### (oude kunststofkleur) -> K-code volgens de kleurenwaaier
        C### (webbingkleur)        -> ongewijzigd, alleen bij B-producten
        overige (M001, X001, K001..K010, onbekende P-codes) -> overgeslagen
                                      en vermeld in het rapport

Koppeling oud -> nieuw artikelnummer via het veld Oud_Artikelnummer in het PIM
en de kolom "Oud artikelnummer" in de omnummeringslijst (bronnen/).

Elke wijziging komt in de Wijzigingslog als gebruiker "oude-website-2023".
Er wordt vooraf een back-up van pim.db gemaakt.

Gebruik:
    python verrijk_uit_oude_website.py                 # proefrun, wijzigt niets
    python verrijk_uit_oude_website.py --uitvoeren     # echt doorvoeren
"""
import csv
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime

import openpyxl

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'pim.db')
CSV_FILE = os.path.join(BASE, 'bronnen', 'AKROH_Product_Database_20231116.csv')
OMNUMMERING = os.path.join(BASE, 'bronnen', 'Omnummering artikelen tbv Timeline 07-26 .xlsx')
RAPPORT = os.path.join(BASE, 'rapporten', 'rapport_oude_website.txt')
GEBRUIKER = 'oude-website-2023'

# Kleurenwaaier: oud kleurnummer -> nieuwe K-code
OUD_NAAR_K = {
    1: 'K903', 2: 'K902', 3: 'K103', 5: 'K504', 6: 'K502', 8: 'K202',
    9: 'K301', 11: 'K701', 12: 'K604', 13: 'K606', 14: 'K603', 17: 'K702',
    18: 'K102', 20: 'K503', 24: 'K402', 25: 'K801', 29: 'K507', 40: 'K601',
    44: 'K505', 62: 'K506', 92: 'K901', 100: 'K605',
}

COL_MODEL, COL_KLEUR, COL_MATEN, COL_VERPAKKING = 2, 23, 25, 26
DIM_FIELDS = ['lengte_cm', 'breedte_cm', 'hoogte_cm', 'diameter_cm',
              'diepte_cm', 'inhoud', 'maatvoering']
LABEL = {'per_doos': 'Per doos', 'maatvoering': 'Maatvoering',
         'beschikbare_kleurcodes': 'Beschikbare kleurcodes'}


def schoon(s):
    return ' / '.join(x.strip() for x in s.replace('\r', '').split('\n') if x.strip())


def zet_kleuren_om(raw, code):
    goed, fout = [], []
    for t in re.split(r'[\s,;/]+', raw):
        if not t:
            continue
        m = re.fullmatch(r'P(\d{3})', t)
        if m and int(m.group(1)) in OUD_NAAR_K:
            goed.append(OUD_NAAR_K[int(m.group(1))])
        elif re.fullmatch(r'C\d{3}', t) and code.startswith('B'):
            goed.append(t)
        else:
            fout.append(t)
    return list(dict.fromkeys(goed)), fout


def main():
    uitvoeren = '--uitvoeren' in sys.argv
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    prods = {r['artikelnummer']: r for r in db.execute('SELECT * FROM products')}

    oud_naar_nieuw = defaultdict(set)
    for c, r in prods.items():
        if (r['oud_artikelnummer'] or '').strip():
            oud_naar_nieuw[r['oud_artikelnummer'].strip()].add(c)
    ws = openpyxl.load_workbook(OMNUMMERING, read_only=True, data_only=True)['Artikelbestand ']
    for r in list(ws.iter_rows(values_only=True))[1:]:
        if r[0] in prods and r[10]:
            oud_naar_nieuw[str(r[10]).strip()].add(r[0])

    with open(CSV_FILE, encoding='cp1252', newline='') as f:
        rows = [r for r in list(csv.reader(f, delimiter=';'))[1:] if len(r) > COL_VERPAKKING and r[COL_MODEL].strip()]

    # Verzamel per PIM-product de waarden uit alle bijbehorende oude rijen
    kandidaten = defaultdict(lambda: defaultdict(list))
    for r in rows:
        oud = r[COL_MODEL].split('-')[0].strip()
        for code in oud_naar_nieuw.get(oud, ()):
            kandidaten[code]['per_doos'].append(schoon(r[COL_VERPAKKING]))
            kandidaten[code]['maatvoering'].append(schoon(r[COL_MATEN]))
            kandidaten[code]['kleur'].append(r[COL_KLEUR])

    wijzigingen, conflicten, niet_vertaald = [], [], defaultdict(set)
    for code, v in sorted(kandidaten.items()):
        p = prods[code]
        if not (p['per_doos'] or '').strip():
            waarden = sorted({x for x in v['per_doos'] if x})
            if len(waarden) == 1:
                wijzigingen.append((code, 'per_doos', waarden[0]))
            elif len(waarden) > 1:
                conflicten.append((code, 'Per doos', waarden))
        if not any((p[f] or '').strip() for f in DIM_FIELDS):
            waarden = sorted({x for x in v['maatvoering'] if x})
            if len(waarden) == 1:
                wijzigingen.append((code, 'maatvoering', waarden[0]))
            elif len(waarden) > 1:
                conflicten.append((code, 'Maatvoering', waarden))
        if not (p['beschikbare_kleurcodes'] or '').strip():
            alle = []
            for raw in v['kleur']:
                goed, fout = zet_kleuren_om(raw, code)
                alle += goed
                for t in fout:
                    niet_vertaald[t].add(code)
            alle = list(dict.fromkeys(alle))
            if alle:
                wijzigingen.append((code, 'beschikbare_kleurcodes', ', '.join(alle)))

    per_veld = Counter(LABEL[f] for _, f, _ in wijzigingen)
    regels = [
        'AKROH PIM — Rapport verrijking uit oude website (CSV 16-11-2023)',
        f'Gegenereerd: {datetime.now().isoformat(timespec="seconds")}',
        f'Modus: {"UITGEVOERD" if uitvoeren else "PROEFRUN (niets gewijzigd)"}',
        '', f'Oude-website-rijen: {len(rows)}  -> gekoppeld aan {len(kandidaten)} PIM-producten',
        f'Aangevulde velden: {len(wijzigingen)}  ({dict(per_veld)})', '',
        '=' * 70, 'AANGEVULD', '=' * 70,
    ]
    regels += [f'  {c}  {LABEL[f]:24} {w}' for c, f, w in wijzigingen]
    regels += ['', '=' * 70, 'OVERGESLAGEN — meerdere verschillende waarden in de oude site', '=' * 70]
    regels += [f'  {c}  {veld:24} {" | ".join(w)}' for c, veld, w in conflicten] or ['  (geen)']
    regels += ['', '=' * 70, 'NIET VERTAALDE KLEURCODES (niet in de kleurenwaaier)', '=' * 70]
    regels += [f'  {t:6} bij {len(c)} product(en): {", ".join(sorted(c))}'
               for t, c in sorted(niet_vertaald.items(), key=lambda x: -len(x[1]))] or ['  (geen)']
    os.makedirs(os.path.dirname(RAPPORT), exist_ok=True)
    with open(RAPPORT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(regels) + '\n')

    print('\n'.join(regels[:7]))
    print(f'Conflicten overgeslagen: {len(conflicten)}; niet-vertaalde kleurcodes: {len(niet_vertaald)}')
    print(f'Rapport: {RAPPORT}')

    if not uitvoeren:
        print('\nProefrun: niets gewijzigd. Draai met --uitvoeren om door te voeren.')
        return
    backup = DB.replace('.db', f'_backup_{datetime.now():%Y%m%d_%H%M%S}.db')
    shutil.copy2(DB, backup)
    print(f'Back-up: {backup}')
    now = datetime.now().isoformat(timespec='seconds')
    for code, veld, waarde in wijzigingen:
        db.execute(f'UPDATE products SET "{veld}" = ?, updated_at = ?, updated_by = ? WHERE artikelnummer = ?',
                   (waarde, now, GEBRUIKER, code))
        db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                   'VALUES (?,?,?,?,?,?,?)', (now, GEBRUIKER, 'veld gewijzigd', code, LABEL[veld], '', waarde))
    db.commit()
    print(f'{len(wijzigingen)} velden bijgewerkt.')


if __name__ == '__main__':
    main()
