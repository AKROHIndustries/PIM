"""
Verrijk het PIM met data uit de officiele artikellijst:
- Kleuren aanvullen (bijzonder: nieuwe kleuren erbij, bestaande behouden)
- Gewicht invullen als nog leeg (mediaan van alle varianten)
- Productsoort invullen/corrigeren op basis van artikelgroep (SPGA/ATLA/HNDA)
- Materiaal invullen als nog leeg
- Oud artikelnummer aanvullen als nog leeg

Alleen bestaande PIM-producten worden bijgewerkt. Er worden GEEN nieuwe producten aangemaakt.
Er wordt een rapport gegenereerd van producten die aandacht nodig hebben.

Gebruik:
    python verrijk_uit_artikellijst.py pad/naar/Artikellijst.xlsx
"""
import os
import sys
import re
import sqlite3
from datetime import datetime
from collections import defaultdict

try:
    import openpyxl
except ImportError:
    print("openpyxl niet geinstalleerd. Installeer met: pip install openpyxl")
    sys.exit(1)

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # de PIM-map
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pim_common as pc  # noqa: E402
DB = os.path.join(BASE, 'pim.db')

BASIS_RE = re.compile(r'^([A-Z]\d{5})')
KLEUR_RE = re.compile(r'^K(\d{3})')

# Artikelgroep -> Productsoort mapping
ARTGROEP_MAP = {'SPGA': 'Spuitgiet', 'ATLA': 'Atelier (webbing)', 'HNDA': 'Inkoop'}
# Bij meerdere artikelgroepen op een basis: prioriteit
GROEP_PRIO = ['ATLA', 'SPGA', 'HNDA']

# Kolom-indexen in de artikellijst (0-based)
COL_ART = 0        # A - Artikelnr
COL_OMS1 = 1       # B - Omschrijving 1
COL_ARTGRP = 19    # T - Artikelgroep
COL_VERKOOP = 20   # U - Verkoop (1 = ja)
COL_GEWICHT = 32   # AG - Gewicht (gram)
COL_MATERIAAL = 39 # AN - Materiaal
COL_OUD_ART = 45   # AT - Oud artikelnummer


def read_lijst(path):
    """Lees de artikellijst, groepeer per basis-artikelnummer (alleen verkoop=1)."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb['Artikelbestand ']
    per_basis = defaultdict(lambda: {
        'kleuren': set(),
        'artgroepen': set(),
        'gewichten': [],
        'materiaal': '',
        'oud_art': '',
    })
    verkoop_total = 0
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0 or not row: continue
        art = row[COL_ART]
        verkoop = row[COL_VERKOOP]
        if not art or (verkoop != 1 and str(verkoop) != '1'): continue
        art = str(art).strip()
        m = BASIS_RE.match(art)
        if not m: continue
        basis = m.group(1)
        verkoop_total += 1
        d = per_basis[basis]
        # kleur uit 2e segment (K###)
        parts = art.split('-')
        if len(parts) >= 2:
            km = KLEUR_RE.match(parts[1])
            if km:
                d['kleuren'].add(km.group(1))
        if row[COL_ARTGRP]:
            d['artgroepen'].add(str(row[COL_ARTGRP]).strip())
        # gewicht
        if row[COL_GEWICHT]:
            try:
                g = float(row[COL_GEWICHT])
                if g > 0:
                    d['gewichten'].append(g)
            except (ValueError, TypeError):
                pass
        # materiaal (eerste niet-lege pakken)
        if not d['materiaal'] and row[COL_MATERIAAL]:
            d['materiaal'] = str(row[COL_MATERIAAL]).strip()
        # oud artikelnummer (eerste niet-lege pakken)
        if not d['oud_art'] and row[COL_OUD_ART]:
            d['oud_art'] = str(row[COL_OUD_ART]).strip()
    print(f"Ingelezen: {verkoop_total} verkoop-regels, {len(per_basis)} unieke basis-artikelen")
    return per_basis


def bepaal_productsoort(artgroepen):
    """Van set artikelgroepen naar productsoort. Prioriteit ATLA > SPGA > HNDA."""
    for prio in GROEP_PRIO:
        if prio in artgroepen:
            return ARTGROEP_MAP[prio]
    return ''


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    path = sys.argv[1]
    if not os.path.exists(path):
        print(f"Bestand niet gevonden: {path}")
        sys.exit(1)
    if not os.path.exists(DB):
        print("pim.db bestaat nog niet. Start eerst de app zodat de database wordt aangemaakt.")
        sys.exit(1)

    per_basis = read_lijst(path)

    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    pim_prods = {r['artikelnummer']: dict(r) for r in db.execute('SELECT * FROM products')}

    # Tellers
    n_kleur = 0
    n_gewicht = 0
    n_soort_nieuw = 0
    n_soort_wijzig = 0
    n_materiaal = 0
    n_oud_art = 0
    n_totaal = 0

    # Rapport-lijsten
    in_pim_niet_in_lijst = []  # 'spookartikelen' - mogelijk verkeerd uit catalogus
    soort_wijzigingen = []      # productsoort werd anders volgens lijst

    now = datetime.now().isoformat(timespec='seconds')

    for code, prod in pim_prods.items():
        if code not in per_basis:
            in_pim_niet_in_lijst.append(code)
            continue
        src = per_basis[code]
        updates = {}
        change_log = []

        # 1. Kleuren aanvullen (behoud bestaande, voeg nieuwe toe)
        huidige_kleuren_raw = prod.get('beschikbare_kleurcodes', '') or ''
        huidige = {c.strip().replace('K', '') for c in huidige_kleuren_raw.split(',') if c.strip()}
        alle_kleuren = huidige | src['kleuren']
        if alle_kleuren != huidige:
            sorted_k = sorted(alle_kleuren)
            updates['beschikbare_kleurcodes'] = ', '.join(f'K{k}' for k in sorted_k)
            change_log.append(('Beschikbare kleurcodes', huidige_kleuren_raw, updates['beschikbare_kleurcodes']))
            n_kleur += 1

        # 2. Gewicht (alleen als leeg)
        if not prod.get('gewicht_gr') and src['gewichten']:
            # mediaan
            g = sorted(src['gewichten'])
            med = g[len(g)//2]
            updates['gewicht_gr'] = f"{med:.1f}"
            change_log.append(('Gewicht (gr)', '', updates['gewicht_gr']))
            n_gewicht += 1

        # 3. Productsoort
        nieuw_soort = bepaal_productsoort(src['artgroepen'])
        huidig_soort = prod.get('productsoort', '') or ''
        if nieuw_soort:
            if not huidig_soort:
                updates['productsoort'] = nieuw_soort
                change_log.append(('Productsoort', '', nieuw_soort))
                n_soort_nieuw += 1
            elif huidig_soort != nieuw_soort:
                updates['productsoort'] = nieuw_soort
                change_log.append(('Productsoort', huidig_soort, nieuw_soort))
                soort_wijzigingen.append((code, huidig_soort, nieuw_soort, sorted(src['artgroepen'])))
                n_soort_wijzig += 1

        # 4. Materiaal (alleen als leeg)
        if not prod.get('materiaal') and src['materiaal']:
            updates['materiaal'] = src['materiaal']
            change_log.append(('Materiaal', '', src['materiaal']))
            n_materiaal += 1

        # 5. Oud artikelnummer (alleen als leeg)
        if not prod.get('oud_artikelnummer') and src['oud_art']:
            updates['oud_artikelnummer'] = src['oud_art']
            change_log.append(('Oud_Artikelnummer', '', src['oud_art']))
            n_oud_art += 1

        # Uitvoeren
        if updates:
            n_totaal += 1
            set_clauses = ', '.join(f'"{k}" = ?' for k in updates)
            values = list(updates.values()) + [now, 'verrijking-lijst', code]
            db.execute(
                f'UPDATE products SET {set_clauses}, updated_at = ?, updated_by = ? WHERE artikelnummer = ?',
                values)
            for veld, oud, nieuw in change_log:
                db.execute(
                    'INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?)',
                    (now, 'verrijking-lijst', 'veld gewijzigd (uit artikellijst)', code, veld, oud, nieuw))

    db.execute('INSERT INTO audit (ts, username, action, product_code) VALUES (?, ?, ?, ?)',
               (now, 'verrijking-lijst',
                f'verrijking uit artikellijst: {n_totaal} producten bijgewerkt', None))
    db.commit()
    db.close()

    print("\n=== Verrijking klaar ===")
    print(f"  {n_totaal} producten bijgewerkt in totaal")
    print(f"  {n_kleur} kleuren aangevuld")
    print(f"  {n_gewicht} gewicht ingevuld")
    print(f"  {n_soort_nieuw} productsoort voor het eerst ingevuld")
    print(f"  {n_soort_wijzig} productsoort gecorrigeerd (huidige waarde was anders)")
    print(f"  {n_materiaal} materiaal ingevuld")
    print(f"  {n_oud_art} oud artikelnummer ingevuld")

    # Rapport genereren
    rapport_pad = os.path.join(pc.RAPPORTEN, 'rapport_verrijking.txt')
    with open(rapport_pad, 'w', encoding='utf-8') as f:
        f.write("AKROH PIM — Rapport verrijking uit artikellijst\n")
        f.write(f"Gegenereerd: {now}\n")
        f.write(f"Bron: {os.path.basename(path)}\n\n")
        f.write("=" * 70 + "\n\n")

        f.write("SAMENVATTING\n")
        f.write(f"  Producten in PIM:               {len(pim_prods)}\n")
        f.write(f"  Producten bijgewerkt:           {n_totaal}\n")
        f.write(f"  Nieuwe productsoort:            {n_soort_nieuw}\n")
        f.write(f"  Gecorrigeerde productsoort:     {n_soort_wijzig}\n")
        f.write(f"  Aangevulde kleuren:             {n_kleur}\n")
        f.write(f"  Aangevulde gewichten:           {n_gewicht}\n")
        f.write(f"  Aangevulde materialen:          {n_materiaal}\n")
        f.write(f"  Aangevulde oude artikelnummers: {n_oud_art}\n\n")

        f.write("=" * 70 + "\n\n")
        f.write(f"AANDACHTSPUNT 1 — Productsoort gewijzigd ({n_soort_wijzig})\n")
        f.write("De volgende producten hadden een productsoort die volgens de\n")
        f.write("officiele artikellijst niet klopte. Controleer deze steekproefsgewijs:\n\n")
        for code, oud, nieuw, artgroepen in soort_wijzigingen:
            f.write(f"  {code}: {oud} -> {nieuw}   (artikelgroep(en) in lijst: {'+'.join(artgroepen)})\n")

        f.write("\n" + "=" * 70 + "\n\n")
        f.write(f"AANDACHTSPUNT 2 — In PIM maar NIET in artikellijst ({len(in_pim_niet_in_lijst)})\n")
        f.write("Deze artikelen staan wel in het PIM maar niet in de verkoop-artikellijst.\n")
        f.write("Mogelijk verkeerd uit de catalogus gelezen (bv marketing-teksten) of\n")
        f.write("uit-productie-genomen. Controleer of deze in het PIM horen te staan.\n\n")
        for code in sorted(in_pim_niet_in_lijst):
            naam = pim_prods[code].get('naam_en', '') or pim_prods[code].get('naam_nl', '')
            f.write(f"  {code}: {naam[:60]}\n")

    print(f"\n  Rapport geschreven naar: {rapport_pad}")
    print("\nHerstart de app en bekijk de wijzigingen (of check de Wijzigingslog).")


if __name__ == '__main__':
    main()
