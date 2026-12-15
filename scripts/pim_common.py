"""
AKROH PIM — gedeelde hulpfuncties voor de scripts in deze map.

Paden, back-up van de database, regels in de Wijzigingslog, de koppeling
oud -> nieuw artikelnummer en de kleurenwaaier staan hier op één plek.
"""
import os
import shutil
import sqlite3
from collections import defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'pim.db')
UPLOADS = os.path.join(ROOT, 'uploads')
BRONNEN = os.path.join(ROOT, 'bronnen')
RAPPORTEN = os.path.join(ROOT, 'rapporten')
EXPORT = os.path.join(ROOT, 'export_beeldbank')
BACKUPS = os.path.join(ROOT, 'backups')
OMNUMMERING = os.path.join(BRONNEN, 'Omnummering artikelen tbv Timeline 07-26 .xlsx')

# Kleurenwaaier: oud kleurnummer (P###) -> nieuwe K-code
OUD_NAAR_K = {
    1: 'K903', 2: 'K902', 3: 'K103', 5: 'K504', 6: 'K502', 8: 'K202',
    9: 'K301', 11: 'K701', 12: 'K604', 13: 'K606', 14: 'K603', 17: 'K702',
    18: 'K102', 20: 'K503', 24: 'K402', 25: 'K801', 29: 'K507', 40: 'K601',
    44: 'K505', 62: 'K506', 92: 'K901', 100: 'K605',
}


def nu():
    return datetime.now().isoformat(timespec='seconds')


def connect(row_factory=False):
    db = sqlite3.connect(DB)
    if row_factory:
        db.row_factory = sqlite3.Row
    return db


def backup_db():
    """Kopie van pim.db in backups/ met datum en tijd; geeft het pad terug."""
    os.makedirs(BACKUPS, exist_ok=True)
    pad = os.path.join(BACKUPS, f'pim_backup_{datetime.now():%Y%m%d_%H%M%S}.db')
    shutil.copy2(DB, pad)
    print(f'Back-up: {pad}')
    return pad


def log_audit(db, gebruiker, actie, code=None, veld=None, oud=None, nieuw=None, ts=None):
    """Regel in de Wijzigingslog, in hetzelfde formaat als de app."""
    db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
               'VALUES (?,?,?,?,?,?,?)', (ts or nu(), gebruiker, actie, code, veld, oud, nieuw))


def oud_naar_nieuw(db):
    """Geeft (alle artikelnummers, {oud nummer: {nieuwe nummers}}) terug, uit
    het veld Oud_Artikelnummer én de omnummeringslijst in bronnen/."""
    prods = {r[0]: (r[1] or '').strip()
             for r in db.execute('SELECT artikelnummer, oud_artikelnummer FROM products')}
    mapping = defaultdict(set)
    for code, oud in prods.items():
        if oud:
            mapping[oud].add(code)
    if os.path.exists(OMNUMMERING):
        import openpyxl
        ws = openpyxl.load_workbook(OMNUMMERING, read_only=True, data_only=True)['Artikelbestand ']
        for r in list(ws.iter_rows(values_only=True))[1:]:
            if r[0] in prods and r[10]:
                mapping[str(r[10]).strip()].add(r[0])
    return set(prods), mapping
