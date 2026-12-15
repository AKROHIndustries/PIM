"""
Migratie: officiele categorieen (uit Nieuwe_indeling_catalogus.xlsx) + veld 'Productsoort'.
Werkt zowel seed_data.json als een bestaande pim.db bij.
Categorieen en Productsoort-waarden zitten in dit script ingebouwd, dus je hoeft
geen los Excel-bestand mee te leveren.

Productsoort-waarden: Inkoop / Atelier (webbing) / Spuitgiet / (leeg)
"""
import json
import os
import re
import sqlite3
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # de PIM-map
SEED = os.path.join(BASE, 'seed_data.json')
DB = os.path.join(BASE, 'pim.db')

MAIN = {'B': 'Collars and webbings', 'C': 'Animal identification', 'D': 'Milking equipment', 'F': 'Calf rearing', 'G': 'Barn supplies', 'H': 'Tools', 'J': 'Custom made', 'K': 'Parts and chains', 'L': 'Automotive', 'M': 'Construction', 'N': 'Others', 'V': 'Klant specifiek', 'W': 'Samples', 'Z': 'loonspuitgieten'}

SUB = {'B01': 'Calf', 'B02': 'Cow', 'B03': 'Bull', 'B04': 'Collars for small animals', 'B05': 'Ankle webbings', 'B06': 'Ankle straps', 'B07': 'Shackles', 'B08': 'Down parts', 'B09': 'Bindings', 'B10': 'Halsters', 'B11': 'Straps with panic snaps', 'B12': 'Webbing by roll', 'B13': 'Accessories', 'B14': 'Ram and sheep supplies', 'B16': 'Dog collars', 'B99': 'Other collars and webbings', 'C01': 'CRS', 'C02': 'Topnumbers', 'C03': 'Neck numbers', 'C04': 'Transponders - housings - weights', 'C05': 'Ear tags', 'C99': 'Other Animal identification', 'D01': 'Milk bucket', 'D02': 'Udder protector', 'D03': 'Liner shells', 'D04': 'Milking machine parts', 'D05': 'Dippers', 'D06': 'Milking wear', 'D07': 'Milk testers', 'D08': 'Cords', 'D99': 'Other Milking equipment', 'F01': 'Calf coats', 'F02': 'Blankets', 'F03': 'Ropes', 'F04': 'Feeding buckets', 'F05': 'Feeding bowl', 'F06': 'Antimilkers', 'F99': 'Other Calf rearing', 'G01': 'Feeding', 'G02': 'Pest control', 'G03': 'Hoof care', 'G04': 'Magnet introducer', 'G05': 'Pig supplies', 'G06': 'Machine cones', 'G07': 'Horse jump stuff', 'G08': 'Fencing', 'G09': 'Poultry', 'G10': 'Wheelbarrow', 'G99': 'Other Barn supplies', 'H01': 'Shovels and spades', 'H02': 'Buckets and tubs', 'H03': 'Toolbox and lid', 'H04': 'Accessories', 'H05': 'Dosing cups', 'H06': 'Jerrycan cap spanners', 'H07': 'Ratchets', 'H99': 'Other Tools', 'K01': 'Rings', 'K02': 'D rings', 'K03': 'Buckles', 'K04': 'Hooks', 'K05': 'Panic snap', 'K07': 'Chains', 'K99': 'Other Parts and chains', 'L01': 'License plate holders', 'L02': 'Tow bar cap', 'L99': 'Other Automotive', 'M01': 'Shims and wedges', 'M02': 'Cones', 'M03': 'Covers', 'M04': 'Pipe clamps', 'M05': 'wall fixation', 'M99': 'Others Construction', 'N01': 'Optic parts', 'N02': 'Printing', 'N03': 'Medical', 'N97': 'Ontwikkeling product / gereedschap', 'N98': 'Transport en Handling', 'N99': 'Other Others', 'V01': 'Lely Industries N.V.', 'V02': 'Datamars', 'V03': 'Agriprom', 'V04': 'Westagroservice', 'V05': 'E. Pearson & Co. Ltd', 'V06': 'Kampa', 'V07': 'Werkman Hoofcare BV', 'V08': 'Zuidberg Frontline Systems BV', 'V09': 'Plasmamade', 'V10': 'Boumatic', 'V11': 'E.N.G.S.', 'V12': 'Weasler', 'V13': 'Merksteijn', 'V14': 'BR Controls', 'V15': 'Eurosafe Solutions', 'V16': 'Roelofsen', 'V17': 'DeLaval', 'V18': 'Wasserbauer', 'V19': 'Noki Lock', 'V20': 'Sundanse', 'V21': 'Enviolo', 'V22': 'AMF Bakery Systems B.V.', 'V23': 'Sypla International B.V.', 'V24': 'Sarapis B.V.', 'V25': 'A.I. Nandi Ltd', 'V26': 'Horka International B.V.', 'V27': 'Lely Internationaal N.V.', 'V28': 'JFC Agri Evolution', 'V29': 'Blue-Label B.V.', 'V30': 'Heres Plastics', 'V31': 'Milan GMBH', 'V32': 'Altrex B.V.', 'V33': 'SCR', 'V34': 'Ijssel Technologie B.V.', 'V35': 'United Driveline Systems B.V.', 'V36': 'ULBO Machinery B.V.', 'V37': 'Comeback Fashion', 'V38': 'Lipica Rijlaarzen P. van Iersel VOF', 'V39': 'Damps b.v.', 'V76': 'Cloud Garden Sentronics BV', 'V99': 'Other customer specifick', 'W01': 'Samples', 'Z01': 'elho', 'K06': 'Parts (other)', 'M06': 'Construction (other)'}


def cat_label(code):
    m = re.match(r'([A-Z])', code)
    if not m:
        return ''
    ltr = m.group(1)
    return ltr + ' - ' + MAIN.get(ltr, ltr)


def subcat_label(code):
    sub = code[:3] if len(code) >= 3 else ''
    return sub + ' - ' + SUB.get(sub, sub)


def guess_productsoort(code):
    """Startwaarde: B-producten (webbing/banden) -> Atelier. Rest leeg (bewust invullen)."""
    if code.startswith('B'):
        return 'Atelier (webbing)'
    return ''


def migrate_seed():
    if not os.path.exists(SEED):
        print('[seed] seed_data.json niet gevonden, overslaan')
        return
    data = json.load(open(SEED, encoding='utf-8'))
    for p in data:
        code = p['Artikelnummer']
        p['Categorie'] = cat_label(code)
        p['Subcategorie'] = subcat_label(code)
        if not p.get('Productsoort'):
            p['Productsoort'] = guess_productsoort(code)
    json.dump(data, open(SEED, 'w', encoding='utf-8'), ensure_ascii=False)
    print('[seed] ' + str(len(data)) + ' producten bijgewerkt (categorieen + Productsoort)')


def migrate_db():
    if not os.path.exists(DB):
        print('[db] pim.db bestaat nog niet - wordt bij eerste start vers geseed.')
        return
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    cols = [r['name'] for r in db.execute('PRAGMA table_info(products)')]
    if 'productsoort' not in cols:
        db.execute("ALTER TABLE products ADD COLUMN productsoort TEXT DEFAULT ''")
        print("[db] kolom 'productsoort' toegevoegd")
    rows = db.execute('SELECT artikelnummer, categorie, subcategorie, productsoort FROM products').fetchall()
    n = 0
    now = datetime.now().isoformat(timespec='seconds')
    for r in rows:
        code = r['artikelnummer']
        new_cat = cat_label(code)
        new_sub = subcat_label(code)
        new_ps = r['productsoort'] or guess_productsoort(code)
        if (new_cat != r['categorie'] or new_sub != r['subcategorie']
                or new_ps != (r['productsoort'] or '')):
            db.execute(
                'UPDATE products SET categorie=?, subcategorie=?, productsoort=? WHERE artikelnummer=?',
                (new_cat, new_sub, new_ps, code))
            n += 1
    db.execute('INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)',
               (now, 'migratie', 'categorieen + productsoort bijgewerkt (' + str(n) + ' producten)', None))
    db.commit()
    db.close()
    print('[db] ' + str(n) + ' producten bijgewerkt')


if __name__ == '__main__':
    migrate_seed()
    migrate_db()
    print()
    print('Klaar. Herstart de app om de wijzigingen te zien.')
