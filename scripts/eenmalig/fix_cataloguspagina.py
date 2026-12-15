"""
Corrigeer catalogus-pagina met -1.
Alle producten waar Catalogus pagina is ingevuld krijgen 1 lager (142 -> 141, 132 -> 131 enz.).

Draai eenmalig:
    python fix_cataloguspagina.py

Idempotent-check: als het script al eens gedraaid is, ziet hij dat en stopt hij
zonder nogmaals -1 te doen (voorkomt dat je per ongeluk dubbel corrigeert).
"""
import os
import sqlite3
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # de PIM-map
DB = os.path.join(BASE, 'pim.db')

if not os.path.exists(DB):
    print(f"pim.db niet gevonden in {BASE}")
    raise SystemExit(1)

db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row

# Al eens gedraaid?
al_gedaan = db.execute(
    "SELECT COUNT(*) FROM audit WHERE action LIKE '%catalogus-pagina bijgesteld -1%'"
).fetchone()[0]
if al_gedaan:
    print("Dit script is al eens gedraaid op deze database. Niks meer te doen.")
    print("(Als je toch nog een keer -1 wilt: verwijder eerst de audit-regel of forceer handmatig.)")
    raise SystemExit(0)

now = datetime.now().isoformat(timespec='seconds')
rows = db.execute(
    "SELECT artikelnummer, catalogus_pagina FROM products WHERE catalogus_pagina != ''"
).fetchall()

n_ok = 0
n_skip = 0
for r in rows:
    try:
        oud = int(r['catalogus_pagina'])
    except (ValueError, TypeError):
        n_skip += 1
        continue
    nieuw = oud - 1
    db.execute(
        "UPDATE products SET catalogus_pagina = ?, updated_at = ?, updated_by = ? WHERE artikelnummer = ?",
        (str(nieuw), now, 'correctie-pagina', r['artikelnummer']))
    db.execute(
        "INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) "
        "VALUES (?,?,?,?,?,?,?)",
        (now, 'correctie-pagina', 'veld gewijzigd', r['artikelnummer'],
         'Catalogus pagina', str(oud), str(nieuw)))
    n_ok += 1

db.execute(
    "INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)",
    (now, 'correctie-pagina',
     f'catalogus-pagina bijgesteld -1 voor {n_ok} producten', None))
db.commit()

r = db.execute(
    "SELECT MIN(CAST(catalogus_pagina AS INTEGER)) mn, "
    "MAX(CAST(catalogus_pagina AS INTEGER)) mx "
    "FROM products WHERE catalogus_pagina != ''"
).fetchone()
db.close()

print(f"Bijgesteld: {n_ok} producten")
if n_skip:
    print(f"Overgeslagen (geen geldig nummer): {n_skip}")
print(f"Nieuwe pagina-range: {r['mn']} tot {r['mx']}")
print("Klaar. Ververs de browser om het te zien.")
