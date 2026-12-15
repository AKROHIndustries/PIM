"""
AKROH PIM — Product Information Management
==========================================
Lokaal draaiende webapplicatie. Start met:  python app.py
Standaard: http://localhost:5000

Eerste keer opstarten:
  - maakt pim.db aan (SQLite)
  - laadt de producten uit seed_data.json
  - maakt standaard admin-account:  admin / akroh2026   (WIJZIG DIT WACHTWOORD!)

Rollen:
  admin  — alles: producten bewerken, gebruikers beheren, audit inzien, verwijderen
  editor — producten bewerken en foto's toevoegen
  viewer — alleen inzien en exporteren
"""

import os
import json
import sqlite3
import csv
import io
import re
import uuid
from datetime import datetime
from functools import wraps

from flask import (Flask, request, session, jsonify, render_template,
                   send_from_directory, Response, redirect, url_for, g)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, 'pim.db')
UPLOAD_DIR = os.path.join(BASE, 'uploads')
THUMB_DIR = os.path.join(BASE, 'thumbs')        # verkleinde foto's (cache, mag weg)
THUMB_SIZES = {400}                             # kaart en fotoraster; klik opent origineel
CACHE_SECONDS = 60 * 60 * 24 * 365              # bestandsnamen zijn uniek -> lang cachen
SEED_FILE = os.path.join(BASE, 'seed_data.json')

ALLOWED_IMG = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
MAX_UPLOAD_MB = 15

# Alle productvelden, in catalogus-icoonvolgorde
FIELDS = [
    'Artikelnummer', 'Oud_Artikelnummer', 'Categorie', 'Subcategorie', 'Productsoort',
    'Naam EN', 'Naam NL', 'Omschrijving EN', 'Omschrijving NL',
    'Lengte (cm)', 'Breedte (cm)', 'Hoogte (cm)', 'Diameter (cm)', 'Diepte (cm)',
    'Gewicht (gr)', 'Gram per meter', 'Inhoud', 'Maatvoering',
    'Per pallet', 'Per doos', 'MOQ', 'Personaliseerbaar',
    'Beschikbare kleurcodes', 'Variaties', 'Materiaal',
    'Catalogus pagina', 'Controleren',
]
# SQL-veilige kolomnamen (mapping veld -> kolom)
def col(f):
    return re.sub(r'[^a-z0-9]+', '_', f.lower()).strip('_')
COLMAP = {f: col(f) for f in FIELDS}

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('PIM_SECRET', 'wijzig-deze-sleutel-op-de-server')
app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_MB * 1024 * 1024


# ─────────────────────────── Database ───────────────────────────
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    """Maak tabellen aan en seed producten + admin-account bij eerste run."""
    db = sqlite3.connect(DB_PATH)
    db.execute('PRAGMA foreign_keys = ON')
    prod_cols = ', '.join(f'"{COLMAP[f]}" TEXT DEFAULT \'\'' for f in FIELDS if f != 'Artikelnummer')
    db.executescript(f'''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'viewer',
            created_at TEXT NOT NULL,
            created_by TEXT
        );
        CREATE TABLE IF NOT EXISTS products (
            artikelnummer TEXT PRIMARY KEY,
            {prod_cols},
            updated_at TEXT,
            updated_by TEXT
        );
        CREATE TABLE IF NOT EXISTS images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_code TEXT NOT NULL,
            filename TEXT NOT NULL,
            original_name TEXT,
            sort_order INTEGER DEFAULT 0,
            uploaded_by TEXT,
            uploaded_at TEXT
        );
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            product_code TEXT,
            field TEXT,
            old_value TEXT,
            new_value TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_code ON audit(product_code);
        CREATE INDEX IF NOT EXISTS idx_img_code ON images(product_code);
    ''')
    # Seed admin
    cur = db.execute('SELECT COUNT(*) c FROM users')
    if cur.fetchone()[0] == 0:
        db.execute(
            'INSERT INTO users (username, password_hash, role, created_at, created_by) VALUES (?,?,?,?,?)',
            ('admin', generate_password_hash('akroh2026'), 'admin',
             datetime.now().isoformat(timespec='seconds'), 'systeem'))
        print('[init] Admin-account aangemaakt: admin / akroh2026  — wijzig dit wachtwoord!')
    # Seed producten
    cur = db.execute('SELECT COUNT(*) c FROM products')
    if cur.fetchone()[0] == 0 and os.path.exists(SEED_FILE):
        with open(SEED_FILE, encoding='utf-8') as f:
            data = json.load(f)
        cols = [COLMAP[f] for f in FIELDS]
        placeholders = ','.join('?' * len(cols))
        colnames = ','.join(f'"{c}"' for c in cols)
        now = datetime.now().isoformat(timespec='seconds')
        for p in data:
            vals = [str(p.get(f, '') or '') for f in FIELDS]
            db.execute(
                f'INSERT OR IGNORE INTO products ({colnames}, updated_at, updated_by) VALUES ({placeholders},?,?)',
                vals + [now, 'import'])
        db.execute('INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)',
                   (now, 'systeem', f'import: {len(data)} producten geladen', None))
        print(f'[init] {len(data)} producten geseed.')
    db.commit()
    db.close()


def log_audit(action, product_code=None, field=None, old=None, new=None):
    db = get_db()
    db.execute(
        'INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) VALUES (?,?,?,?,?,?,?)',
        (datetime.now().isoformat(timespec='seconds'),
         session.get('username', '?'), action, product_code, field, old, new))


# ─────────────────────────── Auth helpers ───────────────────────────
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'username' not in session:
            if request.path.startswith('/api/'):
                return jsonify(error='niet ingelogd'), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return wrapper

def role_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if 'username' not in session:
                return jsonify(error='niet ingelogd'), 401
            if session.get('role') not in roles:
                return jsonify(error='onvoldoende rechten'), 403
            return f(*args, **kwargs)
        return wrapper
    return deco

CAN_EDIT = ('admin', 'editor')


# ─────────────────────────── Pagina's ───────────────────────────
@app.route('/login')
def login_page():
    if 'username' in session:
        return redirect('/')
    return render_template('login.html')

@app.route('/')
@login_required
def index():
    return render_template('index.html',
                           username=session['username'],
                           role=session['role'])

@app.route('/uploads/<path:filename>')
@login_required
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename, max_age=CACHE_SECONDS)


def thumb_path(size, filename):
    return os.path.join(THUMB_DIR, str(size), os.path.splitext(filename)[0] + '.webp')


def make_thumb(size, filename):
    """Maakt (eenmalig) een verkleinde WebP van een upload. Geeft het pad terug,
    of None als het origineel niet te lezen is."""
    out = thumb_path(size, filename)
    src = os.path.join(UPLOAD_DIR, filename)
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return out
    from PIL import Image
    try:
        with Image.open(src) as im:
            im.draft('RGB', (size, size))        # snelle JPEG-voorverkleining
            im = im.convert('RGBA')
            im.thumbnail((size, size), Image.LANCZOS)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            im.save(out, 'WEBP', quality=82, method=4)
    except (OSError, ValueError):
        return None
    return out


def remove_upload(filename):
    """Verwijdert een upload en de bijbehorende thumbnails."""
    for path in [os.path.join(UPLOAD_DIR, filename)] + [thumb_path(s, filename) for s in THUMB_SIZES]:
        try:
            os.remove(path)
        except OSError:
            pass


@app.route('/thumbs/<int:size>/<path:filename>')
@login_required
def thumbnail(size, filename):
    filename = secure_filename(filename)
    if size not in THUMB_SIZES or not os.path.exists(os.path.join(UPLOAD_DIR, filename)):
        return jsonify(error='niet gevonden'), 404
    out = make_thumb(size, filename)
    if out is None:   # onleesbaar beeld: lever het origineel
        return send_from_directory(UPLOAD_DIR, filename, max_age=CACHE_SECONDS)
    return send_from_directory(os.path.dirname(out), os.path.basename(out), max_age=CACHE_SECONDS)


# ─────────────────────────── Auth API ───────────────────────────
@app.route('/api/login', methods=['POST'])
def api_login():
    d = request.get_json(silent=True) or {}
    username = (d.get('username') or '').strip()
    password = d.get('password') or ''
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    if not row or not check_password_hash(row['password_hash'], password):
        return jsonify(error='Onjuiste gebruikersnaam of wachtwoord'), 401
    session['username'] = row['username']
    session['role'] = row['role']
    log_audit('inloggen')
    db.commit()
    return jsonify(ok=True, username=row['username'], role=row['role'])

@app.route('/api/logout', methods=['POST'])
def api_logout():
    if 'username' in session:
        log_audit('uitloggen')
        get_db().commit()
    session.clear()
    return jsonify(ok=True)

@app.route('/api/me')
@login_required
def api_me():
    return jsonify(username=session['username'], role=session['role'])


# ─────────────────────────── Producten API ───────────────────────────
def row_to_product(row):
    p = {}
    for f in FIELDS:
        p[f] = row[COLMAP[f]]
    p['updated_at'] = row['updated_at']
    p['updated_by'] = row['updated_by']
    return p

@app.route('/api/products')
@login_required
def api_products():
    db = get_db()
    rows = db.execute('SELECT * FROM products ORDER BY artikelnummer').fetchall()
    products = [row_to_product(r) for r in rows]
    # afbeelding-aantallen + eerste thumbnail per product
    imgs = db.execute(
        'SELECT product_code, id, filename FROM images ORDER BY product_code, sort_order, id').fetchall()
    by_code = {}
    for im in imgs:
        by_code.setdefault(im['product_code'], []).append(
            {'id': im['id'], 'filename': im['filename']})
    for p in products:
        lst = by_code.get(p['Artikelnummer'], [])
        p['image_count'] = len(lst)
        p['thumbnail'] = lst[0]['filename'] if lst else None
    return jsonify(products)

@app.route('/api/products/<code>')
@login_required
def api_product(code):
    db = get_db()
    row = db.execute('SELECT * FROM products WHERE artikelnummer = ?', (code,)).fetchone()
    if not row:
        return jsonify(error='niet gevonden'), 404
    p = row_to_product(row)
    p['images'] = [dict(r) for r in db.execute(
        'SELECT id, filename, original_name, uploaded_by, uploaded_at FROM images '
        'WHERE product_code = ? ORDER BY sort_order, id', (code,)).fetchall()]
    return jsonify(p)

@app.route('/api/products', methods=['POST'])
@role_required(*CAN_EDIT)
def api_product_create():
    d = request.get_json(silent=True) or {}
    code = (d.get('Artikelnummer') or '').strip()
    if not code:
        return jsonify(error='Artikelnummer is verplicht'), 400
    db = get_db()
    if db.execute('SELECT 1 FROM products WHERE artikelnummer = ?', (code,)).fetchone():
        return jsonify(error='Artikelnummer bestaat al'), 409
    now = datetime.now().isoformat(timespec='seconds')
    cols = [COLMAP[f] for f in FIELDS]
    vals = [str(d.get(f, '') or '') for f in FIELDS]
    db.execute(
        f'INSERT INTO products ({",".join(chr(34)+c+chr(34) for c in cols)}, updated_at, updated_by) '
        f'VALUES ({",".join("?"*len(cols))},?,?)',
        vals + [now, session['username']])
    log_audit('product aangemaakt', code)
    db.commit()
    return jsonify(ok=True, code=code)

@app.route('/api/products/<code>', methods=['PUT'])
@role_required(*CAN_EDIT)
def api_product_update(code):
    d = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute('SELECT * FROM products WHERE artikelnummer = ?', (code,)).fetchone()
    if not row:
        return jsonify(error='niet gevonden'), 404
    old = row_to_product(row)
    changes = []
    for f in FIELDS:
        if f in d:
            new_val = str(d[f] or '').strip()
            old_val = str(old[f] or '')
            if new_val != old_val:
                changes.append((f, old_val, new_val))
    if not changes:
        return jsonify(ok=True, changes=0)
    now = datetime.now().isoformat(timespec='seconds')
    new_code = code
    for f, ov, nv in changes:
        if f == 'Artikelnummer':
            new_code = nv
    # eerst velden updaten
    sets = ', '.join(f'"{COLMAP[f]}" = ?' for f, _, _ in changes)
    db.execute(
        f'UPDATE products SET {sets}, updated_at = ?, updated_by = ? WHERE artikelnummer = ?',
        [nv for _, _, nv in changes] + [now, session['username'], code])
    # afbeeldingen mee laten verhuizen bij codewijziging
    if new_code != code:
        db.execute('UPDATE images SET product_code = ? WHERE product_code = ?', (new_code, code))
    for f, ov, nv in changes:
        log_audit('veld gewijzigd', new_code, f, ov, nv)
    db.commit()
    return jsonify(ok=True, changes=len(changes), code=new_code)

@app.route('/api/products/<code>', methods=['DELETE'])
@role_required('admin')
def api_product_delete(code):
    db = get_db()
    for im in db.execute('SELECT filename FROM images WHERE product_code = ?', (code,)).fetchall():
        remove_upload(im['filename'])
    db.execute('DELETE FROM images WHERE product_code = ?', (code,))
    db.execute('DELETE FROM products WHERE artikelnummer = ?', (code,))
    log_audit('product verwijderd', code)
    db.commit()
    return jsonify(ok=True)


# ─────────────────────────── Afbeeldingen ───────────────────────────
@app.route('/api/products/<code>/images', methods=['POST'])
@role_required(*CAN_EDIT)
def api_upload_image(code):
    db = get_db()
    if not db.execute('SELECT 1 FROM products WHERE artikelnummer = ?', (code,)).fetchone():
        return jsonify(error='product niet gevonden'), 404
    files = request.files.getlist('images') or request.files.getlist('file')
    saved = []
    for f in files:
        ext = os.path.splitext(f.filename or '')[1].lower()
        if ext not in ALLOWED_IMG:
            continue
        safe_code = re.sub(r'[^A-Za-z0-9_-]', '_', code)
        fname = f'{safe_code}_{uuid.uuid4().hex[:10]}{ext}'
        f.save(os.path.join(UPLOAD_DIR, fname))
        db.execute(
            'INSERT INTO images (product_code, filename, original_name, uploaded_by, uploaded_at) '
            'VALUES (?,?,?,?,?)',
            (code, fname, secure_filename(f.filename or ''),
             session['username'], datetime.now().isoformat(timespec='seconds')))
        saved.append(fname)
    if saved:
        log_audit(f'{len(saved)} afbeelding(en) toegevoegd', code)
    db.commit()
    return jsonify(ok=True, saved=saved)

@app.route('/api/images/<int:img_id>', methods=['DELETE'])
@role_required(*CAN_EDIT)
def api_delete_image(img_id):
    db = get_db()
    row = db.execute('SELECT * FROM images WHERE id = ?', (img_id,)).fetchone()
    if not row:
        return jsonify(error='niet gevonden'), 404
    remove_upload(row['filename'])
    db.execute('DELETE FROM images WHERE id = ?', (img_id,))
    log_audit('afbeelding verwijderd', row['product_code'])
    db.commit()
    return jsonify(ok=True)


# ─────────────────────────── Export ───────────────────────────
@app.route('/api/export/csv')
@login_required
def api_export_csv():
    db = get_db()
    rows = db.execute('SELECT * FROM products ORDER BY artikelnummer').fetchall()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';', quoting=csv.QUOTE_MINIMAL, lineterminator='\r\n')
    w.writerow(FIELDS)
    for r in rows:
        w.writerow([r[COLMAP[f]] or '' for f in FIELDS])
    log_audit('CSV geëxporteerd')
    db.commit()
    data = '\ufeff' + buf.getvalue()
    return Response(
        data, mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition':
                 f'attachment; filename=AKROH_PIM_export_{datetime.now():%Y%m%d}.csv'})

@app.route('/api/export/json')
@login_required
def api_export_json():
    db = get_db()
    rows = db.execute('SELECT * FROM products ORDER BY artikelnummer').fetchall()
    imgs = db.execute('SELECT product_code, filename FROM images ORDER BY sort_order, id').fetchall()
    by_code = {}
    for im in imgs:
        by_code.setdefault(im['product_code'], []).append(im['filename'])
    out = []
    for r in rows:
        p = {f: r[COLMAP[f]] or '' for f in FIELDS}
        p['afbeeldingen'] = by_code.get(r['artikelnummer'], [])
        out.append(p)
    log_audit('JSON geëxporteerd')
    db.commit()
    return Response(
        json.dumps(out, ensure_ascii=False, indent=1),
        mimetype='application/json',
        headers={'Content-Disposition':
                 f'attachment; filename=AKROH_PIM_export_{datetime.now():%Y%m%d}.json'})


# ─────────────────────────── Import ───────────────────────────
def _norm_header(h):
    """Header-namen normaliseren zodat 'Naam EN', 'naam_en', 'NAAM EN' allemaal matchen."""
    return re.sub(r'[^a-z0-9]+', '', str(h or '').lower())

# Herkende varianten per veld (allemaal genormaliseerd)
IMPORT_ALIASES = {
    'Artikelnummer':          ['artikelnummer', 'artikelnr', 'artnr', 'artikel', 'sku', 'code'],
    'Oud_Artikelnummer':      ['oudartikelnummer', 'oudartnr', 'oldartikelnr', 'oudnummer'],
    'Categorie':              ['categorie', 'category'],
    'Subcategorie':           ['subcategorie', 'subcategory'],
    'Productsoort':           ['productsoort', 'soort', 'artikelgroep', 'artikelsoort'],
    'Naam EN':                ['naamen', 'nameeen', 'engelsenaam', 'nameen', 'englishname'],
    'Naam NL':                ['naamnl', 'nederlandsenaam', 'omschrijving', 'omschrijving1', 'oms1', 'naam'],
    'Omschrijving EN':        ['omschrijvingen', 'descriptionen', 'englishdescription'],
    'Omschrijving NL':        ['omschrijvingnl', 'description', 'omschrijving2', 'nederlandseomschrijving'],
    'Lengte (cm)':            ['lengte', 'lengtecm', 'lengte_cm', 'length', 'lengthcm'],
    'Breedte (cm)':           ['breedte', 'breedtecm', 'width', 'widthcm'],
    'Hoogte (cm)':            ['hoogte', 'hoogtecm', 'height', 'heightcm'],
    'Diameter (cm)':          ['diameter', 'diametercm'],
    'Diepte (cm)':            ['diepte', 'dieptecm', 'depth'],
    'Gewicht (gr)':           ['gewicht', 'gewichtgr', 'gewichtgram', 'weight', 'weightg'],
    'Gram per meter':         ['grampermeter', 'gpermeter'],
    'Inhoud':                 ['inhoud', 'volume', 'content'],
    'Maatvoering':            ['maatvoering'],
    'Per pallet':             ['perpallet', 'pallet'],
    'Per doos':               ['perdoos', 'doos', 'carton', 'perkarton'],
    'MOQ':                    ['moq', 'minbestelhoeveelheid', 'minimalebestelhoeveelheid'],
    'Personaliseerbaar':      ['personaliseerbaar', 'bedrukbaar', 'personalizable'],
    'Beschikbare kleurcodes': ['beschikbarekleurcodes', 'kleurcodes', 'kleuren', 'colors'],
    'Variaties':              ['variaties', 'variations'],
    'Materiaal':              ['materiaal', 'material'],
    'Catalogus pagina':       ['cataloguspagina', 'catalogpagina', 'catalog', 'pagina', 'page'],
    'Controleren':            ['controleren', 'controle', 'check'],
}


def _match_header(h):
    """Match een kolom-header naar een PIM-veld, of None."""
    key = _norm_header(h)
    if not key:
        return None
    for field, aliases in IMPORT_ALIASES.items():
        if key in aliases or key == _norm_header(field):
            return field
    return None


def _parse_upload_to_rows(file_storage):
    """Lees een geuploade CSV, TSV of XLSX en geef (headers, rows-als-list-of-dicts)."""
    name = (file_storage.filename or '').lower()
    ext = os.path.splitext(name)[1]
    data = file_storage.read()
    if ext == '.xlsx':
        try:
            import openpyxl
        except ImportError:
            raise RuntimeError('openpyxl is niet geïnstalleerd - draai: pip install openpyxl')
        from io import BytesIO
        wb = openpyxl.load_workbook(BytesIO(data), data_only=True, read_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers = list(next(rows_iter, []) or [])
        rows = []
        for r in rows_iter:
            if not r or all(c is None or str(c).strip() == '' for c in r):
                continue
            rows.append({h: r[i] if i < len(r) else None for i, h in enumerate(headers)})
        return headers, rows
    # CSV / TSV: probeer delimiter te detecteren
    text = data.decode('utf-8-sig', errors='replace')
    sample = text[:2048]
    delim = ';' if sample.count(';') > sample.count(',') else ','
    if '\t' in sample and sample.count('\t') > sample.count(delim):
        delim = '\t'
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    headers = next(reader, [])
    rows = []
    for r in reader:
        if not r or all(not str(c).strip() for c in r):
            continue
        rows.append({h: r[i] if i < len(r) else None for i, h in enumerate(headers)})
    return headers, rows


@app.route('/api/import/preview', methods=['POST'])
@role_required('admin')
def api_import_preview():
    """Stap 1: bestand ontvangen, headers matchen, samenvatting geven — nog niks opslaan."""
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify(error='Geen bestand ontvangen'), 400
    try:
        headers, rows = _parse_upload_to_rows(f)
    except Exception as e:
        return jsonify(error=f'Kon bestand niet lezen: {e}'), 400
    # Herken kolommen
    matched = {}  # kolom-header -> PIM-veld
    unmatched = []
    for h in headers:
        f_match = _match_header(h)
        if f_match:
            matched[str(h)] = f_match
        else:
            unmatched.append(str(h))
    # Moet artikelnummer-kolom hebben
    if 'Artikelnummer' not in matched.values():
        return jsonify(error='Geen artikelnummer-kolom herkend. Gebruik een kolom "Artikelnummer" of "Artikelnr".'), 400
    art_col = next(k for k, v in matched.items() if v == 'Artikelnummer')

    db = get_db()
    bestaande = {r['artikelnummer'] for r in db.execute('SELECT artikelnummer FROM products')}
    n_update = n_nieuw = n_leeg = 0
    voorbeeld = []
    for row in rows:
        code = str(row.get(art_col, '') or '').strip()
        if not code:
            n_leeg += 1
            continue
        if code in bestaande:
            n_update += 1
        else:
            n_nieuw += 1
        if len(voorbeeld) < 5:
            v = {'Artikelnummer': code}
            for col, field in matched.items():
                if field == 'Artikelnummer': continue
                val = str(row.get(col, '') or '').strip()
                if val: v[field] = val[:60]
            v['_status'] = 'update' if code in bestaande else 'nieuw'
            voorbeeld.append(v)

    return jsonify(
        matched=matched,
        unmatched=unmatched,
        totaal_rijen=len(rows),
        te_updaten=n_update,
        toe_te_voegen=n_nieuw,
        lege_regels=n_leeg,
        voorbeeld=voorbeeld,
    )


@app.route('/api/import/commit', methods=['POST'])
@role_required('admin')
def api_import_commit():
    """Stap 2: definitief importeren. Bestaande producten worden bijgewerkt (ERP is leidend),
    nieuwe producten worden aangemaakt. Producten die niet in het importbestand staan blijven onaangetast."""
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify(error='Geen bestand ontvangen'), 400
    try:
        headers, rows = _parse_upload_to_rows(f)
    except Exception as e:
        return jsonify(error=f'Kon bestand niet lezen: {e}'), 400
    matched = {}
    for h in headers:
        m = _match_header(h)
        if m: matched[str(h)] = m
    if 'Artikelnummer' not in matched.values():
        return jsonify(error='Geen artikelnummer-kolom herkend'), 400
    art_col = next(k for k, v in matched.items() if v == 'Artikelnummer')

    db = get_db()
    bestaande = {r['artikelnummer']: dict(r) for r in db.execute('SELECT * FROM products')}
    now = datetime.now().isoformat(timespec='seconds')
    n_update = n_nieuw = n_skip = 0
    changed_fields = 0

    for row in rows:
        code = str(row.get(art_col, '') or '').strip()
        if not code:
            n_skip += 1
            continue
        # bouw dict van (PIM-veld -> nieuwe waarde) uit deze rij
        rowvals = {}
        for col, field in matched.items():
            v = row.get(col)
            if v is None: continue
            s = str(v).strip()
            if not s: continue
            rowvals[field] = s

        if code in bestaande:
            # Bijwerken: ERP is leidend voor alle aangeleverde velden (overschrijft)
            old = bestaande[code]
            sets = []
            values = []
            for field, new_val in rowvals.items():
                if field == 'Artikelnummer': continue
                old_val = str(old.get(COLMAP[field], '') or '')
                if new_val == old_val: continue
                sets.append(f'"{COLMAP[field]}" = ?')
                values.append(new_val)
                db.execute(
                    'INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                    'VALUES (?,?,?,?,?,?,?)',
                    (now, session['username'], 'veld gewijzigd (import)', code, field, old_val, new_val))
                changed_fields += 1
            if sets:
                db.execute(
                    f'UPDATE products SET {", ".join(sets)}, updated_at = ?, updated_by = ? WHERE artikelnummer = ?',
                    values + [now, session['username'] + ' (import)', code])
                n_update += 1
            else:
                n_skip += 1
        else:
            # Nieuw product aanmaken
            cols_to_set = [COLMAP[f] for f in FIELDS]
            vals = [str(rowvals.get(f, '') or '') for f in FIELDS]
            colnames = ','.join(f'"{c}"' for c in cols_to_set)
            db.execute(
                f'INSERT INTO products ({colnames}, updated_at, updated_by) '
                f'VALUES ({",".join("?"*len(cols_to_set))},?,?)',
                vals + [now, session['username'] + ' (import)'])
            db.execute(
                'INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)',
                (now, session['username'], 'product aangemaakt (import)', code))
            n_nieuw += 1

    db.execute(
        'INSERT INTO audit (ts, username, action, product_code) VALUES (?,?,?,?)',
        (now, session['username'],
         f'import: {n_update} bijgewerkt, {n_nieuw} nieuw, {changed_fields} veldwijzigingen', None))
    db.commit()
    return jsonify(ok=True, geupdatet=n_update, nieuw=n_nieuw, ongewijzigd=n_skip, veldwijzigingen=changed_fields)


# ─────────────────────────── Audit ───────────────────────────
@app.route('/api/audit')
@role_required('admin')
def api_audit():
    q = request.args.get('q', '').strip()
    limit = min(int(request.args.get('limit', 300)), 2000)
    db = get_db()
    if q:
        rows = db.execute(
            'SELECT * FROM audit WHERE product_code LIKE ? OR username LIKE ? OR action LIKE ? '
            'ORDER BY id DESC LIMIT ?', (f'%{q}%', f'%{q}%', f'%{q}%', limit)).fetchall()
    else:
        rows = db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    return jsonify([dict(r) for r in rows])


# ─────────────────────────── Gebruikers ───────────────────────────
@app.route('/api/users')
@role_required('admin')
def api_users():
    db = get_db()
    rows = db.execute(
        'SELECT id, username, role, created_at, created_by FROM users ORDER BY username').fetchall()
    return jsonify([dict(r) for r in rows])

@app.route('/api/users', methods=['POST'])
@role_required('admin')
def api_user_create():
    d = request.get_json(silent=True) or {}
    username = (d.get('username') or '').strip()
    password = d.get('password') or ''
    role = d.get('role') or 'viewer'
    if not username or not password:
        return jsonify(error='Gebruikersnaam en wachtwoord zijn verplicht'), 400
    if role not in ('admin', 'editor', 'viewer'):
        return jsonify(error='Ongeldige rol'), 400
    if len(password) < 6:
        return jsonify(error='Wachtwoord moet minimaal 6 tekens zijn'), 400
    db = get_db()
    try:
        db.execute(
            'INSERT INTO users (username, password_hash, role, created_at, created_by) VALUES (?,?,?,?,?)',
            (username, generate_password_hash(password), role,
             datetime.now().isoformat(timespec='seconds'), session['username']))
    except sqlite3.IntegrityError:
        return jsonify(error='Gebruikersnaam bestaat al'), 409
    log_audit(f'gebruiker aangemaakt: {username} ({role})')
    db.commit()
    return jsonify(ok=True)

@app.route('/api/users/<int:uid>', methods=['PUT'])
@role_required('admin')
def api_user_update(uid):
    d = request.get_json(silent=True) or {}
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE id = ?', (uid,)).fetchone()
    if not row:
        return jsonify(error='niet gevonden'), 404
    changes = []
    if d.get('password'):
        if len(d['password']) < 6:
            return jsonify(error='Wachtwoord moet minimaal 6 tekens zijn'), 400
        db.execute('UPDATE users SET password_hash = ? WHERE id = ?',
                   (generate_password_hash(d['password']), uid))
        changes.append('wachtwoord')
    if d.get('role') and d['role'] in ('admin', 'editor', 'viewer') and d['role'] != row['role']:
        # bescherm: laatste admin mag niet gedegradeerd worden
        if row['role'] == 'admin':
            admins = db.execute("SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()['c']
            if admins <= 1:
                return jsonify(error='Kan de laatste admin niet degraderen'), 400
        db.execute('UPDATE users SET role = ? WHERE id = ?', (d['role'], uid))
        changes.append(f"rol → {d['role']}")
    if changes:
        log_audit(f"gebruiker gewijzigd: {row['username']} ({', '.join(changes)})")
        db.commit()
    return jsonify(ok=True)

@app.route('/api/users/<int:uid>', methods=['DELETE'])
@role_required('admin')
def api_user_delete(uid):
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE id = ?', (uid,)).fetchone()
    if not row:
        return jsonify(error='niet gevonden'), 404
    if row['username'] == session['username']:
        return jsonify(error='Je kunt jezelf niet verwijderen'), 400
    if row['role'] == 'admin':
        admins = db.execute("SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()['c']
        if admins <= 1:
            return jsonify(error='Kan de laatste admin niet verwijderen'), 400
    db.execute('DELETE FROM users WHERE id = ?', (uid,))
    log_audit(f"gebruiker verwijderd: {row['username']}")
    db.commit()
    return jsonify(ok=True)


# ─────────────────────────── Statistiek ───────────────────────────
@app.route('/api/stats')
@login_required
def api_stats():
    db = get_db()
    total = db.execute('SELECT COUNT(*) c FROM products').fetchone()['c']
    cats = db.execute(f'SELECT COUNT(DISTINCT "{COLMAP["Categorie"]}") c FROM products').fetchone()['c']

    # "Te controleren" = handmatige opmerking OF geen afmeting OF geen foto.
    dim_cols = [COLMAP[f] for f in ('Lengte (cm)', 'Breedte (cm)', 'Hoogte (cm)',
                                    'Diameter (cm)', 'Diepte (cm)', 'Inhoud', 'Maatvoering')]
    codes_with_img = {r['product_code'] for r in
                      db.execute('SELECT DISTINCT product_code FROM images').fetchall()}
    check = 0
    for r in db.execute('SELECT * FROM products').fetchall():
        manual = (r[COLMAP['Controleren']] or '').strip()
        has_dim = any((r[c] or '').strip() for c in dim_cols)
        has_img = r[COLMAP['Artikelnummer']] in codes_with_img
        if manual or not has_dim or not has_img:
            check += 1
    with_img = db.execute('SELECT COUNT(DISTINCT product_code) c FROM images').fetchone()['c']
    return jsonify(total=total, categories=cats, needs_check=check, with_images=with_img)


def warm_thumbs():
    """Maakt op de achtergrond alle ontbrekende kaart-thumbnails aan."""
    for fn in sorted(os.listdir(UPLOAD_DIR)):
        if os.path.splitext(fn)[1].lower() in ALLOWED_IMG:
            make_thumb(400, fn)


if __name__ == '__main__':
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    init_db()
    import threading
    threading.Thread(target=warm_thumbs, daemon=True).start()
    print()
    print('  AKROH PIM draait op:  http://localhost:5000')
    print('  Standaard login:      admin / akroh2026')
    print()
    app.run(host='0.0.0.0', port=5000, debug=False)
