/* ═══════════════════════════════════════════════════════════
   AKROH PIM — applicatielogica
   ═══════════════════════════════════════════════════════════ */
'use strict';

const ROLE = window.PIM_ROLE;
const USER = window.PIM_USER;
const CAN_EDIT = ROLE === 'admin' || ROLE === 'editor';
document.body.dataset.role = ROLE;

const FIELDS = ["Artikelnummer","Oud_Artikelnummer","Categorie","Subcategorie","Productsoort",
  "Naam EN","Naam NL","Omschrijving EN","Omschrijving NL",
  "Lengte (cm)","Breedte (cm)","Hoogte (cm)","Diameter (cm)","Diepte (cm)",
  "Gewicht (gr)","Gram per meter","Inhoud","Maatvoering",
  "Per pallet","Per doos","MOQ","Personaliseerbaar",
  "Beschikbare kleurcodes","Variaties","Materiaal","Catalogus pagina","Controleren"];

const PRODUCTSOORTEN = ["", "Inkoop", "Atelier (webbing)", "Spuitgiet"];

/* Velden die als "afmeting" tellen. Een product heeft afmeting-info zodra
   minstens één hiervan gevuld is. */
const DIMENSION_FIELDS = ["Lengte (cm)", "Breedte (cm)", "Hoogte (cm)",
  "Diameter (cm)", "Diepte (cm)", "Inhoud", "Maatvoering"];

/* Bepaalt of een product aandacht nodig heeft en waarom.
   Geeft een lijst met redenen terug (leeg = alles in orde). */
function hasNoFormaat(p) {
  return !DIMENSION_FIELDS.some(f => String(p[f] || "").trim());
}
function hasNoFoto(p) { return !p.image_count; }
function checkReasons(p) {
  const reasons = [];
  if (p.Controleren) reasons.push(p.Controleren);
  if (hasNoFormaat(p)) reasons.push("Geen formaat-informatie");
  if (hasNoFoto(p)) reasons.push("Geen foto");
  return reasons;
}
function needsCheck(p) { return checkReasons(p).length > 0; }

/* AKROH kleurcode → hex (uit kleurenwaaier) */
const COLORMAP = {
 "101":"#F9A800","102":"#FACA30","103":"#F9A800","104":"#FFB200","152":"#E25303",
 "201":"#FFB200","202":"#E25303","203":"#BB1E10","204":"#A52019","207":"#CF5392",
 "301":"#BB1E10","302":"#A52019","310":"#BB1E10","311":"#A52019","312":"#BB1E10",
 "313":"#A52019","314":"#BB1E10","402":"#844C82","410":"#844C82","411":"#CF5392",
 "412":"#A4ECFF","413":"#844C82","502":"#00A8E2","503":"#0580C3","504":"#1529A0",
 "505":"#844C82","506":"#01214F","507":"#058B8C","510":"#00A8E2","511":"#0580C3",
 "512":"#1529A0","513":"#01214F","514":"#058B8C","601":"#CAD510","603":"#669933",
 "604":"#03823F","605":"#335A28","606":"#04574B","610":"#51E503","611":"#CAD510",
 "612":"#669933","613":"#03823F","614":"#335A28","615":"#888E40","616":"#628980",
 "701":"#AAB0B2","702":"#434649","710":"#9E9795","711":"#AAB0B2","712":"#434649",
 "714":"#335A28","715":"#888E40","801":"#DDC49A","810":"#DDC49A","811":"#9D622B",
 "812":"#4C2B20","901":"#d9d9d9","902":"#ffffff","903":"#000000","910":"#d9d9d9",
 "911":"#DDC49A","912":"#9D622B","913":"#4C2B20","914":"#888E40",
 "010":"#d9d9d9","011":"#d9d9d9","105":"#FACA30","106":"#F9A800","107":"#FFB200",
 "108":"#FACA30","109":"#F9A800","110":"#FFFF00","111":"#FACA30","112":"#F9A800",
 "113":"#FFB200","114":"#FACA30","115":"#F9A800","116":"#FFB200","117":"#FACA30",
 "118":"#F9A800","119":"#FFB200","197":"#E25303","199":"#BB1E10","200":"#E25303",
 "210":"#E25303","211":"#CF5392"
};

let products = [];
let currentView = 'products';
let displayMode = 'grid';
let activeCat = null;
let activeSub = null;
let activeSoort = null;
let checkFilter = null;  // null | 'all' | 'nofoto' | 'noformaat' | 'opmerking'
let editingCode = null;
let searchTimer = null;

/* ─────────── API helper ─────────── */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body instanceof FormData ? {} : {'Content-Type': 'application/json'},
    ...opts,
  });
  if (res.status === 401) { location.href = '/login'; throw new Error('sessie verlopen'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `fout ${res.status}`);
  return data;
}

/* ─────────── Init ─────────── */
async function init() {
  document.getElementById('uname').textContent = USER;
  document.getElementById('urole').textContent = ROLE;
  document.getElementById('avatar').textContent = USER.slice(0, 2).toUpperCase();

  document.querySelectorAll('.nav-item').forEach(b =>
    b.addEventListener('click', () => switchView(b.dataset.view)));

  document.getElementById('search').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(render, 120);
  });

  const dd = document.querySelector('.dropdown');
  document.getElementById('exportbtn').addEventListener('click', e => {
    e.stopPropagation(); dd.classList.toggle('open');
  });
  document.addEventListener('click', () => dd.classList.remove('open'));
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { closeDrawer(); closeImport(); }
  });

  await reload();
}

async function reload() {
  products = await api('/api/products');
  buildSidebar();
  updateStats();
  render();
}

async function updateStats() {
  const s = await api('/api/stats');
  document.getElementById('topstats').innerHTML =
    `<div class="stat"><b>${s.total}</b><span>producten</span></div>` +
    `<div class="stat"><b>${s.with_images}</b><span>met foto</span></div>` +
    `<div class="stat"><b>${s.needs_check}</b><span>controleren</span></div>`;
}

/* ─────────── Sidebar filters ─────────── */
function buildSidebar() {
  const nAll = products.filter(needsCheck).length;
  const nFoto = products.filter(hasNoFoto).length;
  const nFormaat = products.filter(hasNoFormaat).length;
  const nOpm = products.filter(p => p.Controleren).length;
  const item = (key, label, count) =>
    `<div class="filter-item warnitem ${checkFilter === key ? 'active' : ''}" onclick="setCheck('${key}')">
       <span>${label}</span><span class="count">${count}</span></div>`;
  document.getElementById('qualfilter').innerHTML =
    item('all', '⚠ Te controleren', nAll) +
    `<div class="qual-sub">` +
    item('nofoto', 'Geen foto', nFoto) +
    item('noformaat', 'Geen formaat', nFormaat) +
    item('opmerking', 'Met opmerking', nOpm) +
    `</div>`;

  // Productsoort-filter
  const soortCounts = {};
  products.forEach(p => { const s = p.Productsoort || ''; if (s) soortCounts[s] = (soortCounts[s] || 0) + 1; });
  const soorten = PRODUCTSOORTEN.filter(s => s);
  const leegCount = products.filter(p => !p.Productsoort).length;
  document.getElementById('soortfilter').innerHTML =
    `<div class="filter-item ${!activeSoort ? 'active' : ''}" onclick="setSoort(null)">
       <span>Alle soorten</span><span class="count">${products.length}</span></div>` +
    soorten.map(s => `<div class="filter-item ${activeSoort === s ? 'active' : ''}"
       onclick="setSoort(${JSON.stringify(s).replace(/"/g, '&quot;')})">
       <span>${esc(s)}</span><span class="count">${soortCounts[s] || 0}</span></div>`).join('') +
    (leegCount ? `<div class="filter-item ${activeSoort === '__leeg__' ? 'active' : ''}" onclick="setSoort('__leeg__')">
       <span>Nog niet ingesteld</span><span class="count">${leegCount}</span></div>` : '');

  // Hoofdcategorieën met inklapbare subcategorieën
  const counts = {};
  const subCounts = {};
  products.forEach(p => {
    const c = p.Categorie || '—';
    counts[c] = (counts[c] || 0) + 1;
    const s = p.Subcategorie || '';
    if (s) {
      subCounts[c] = subCounts[c] || {};
      subCounts[c][s] = (subCounts[c][s] || 0) + 1;
    }
  });
  const cats = Object.keys(counts).sort();

  const allActive = !activeCat && !activeSub;
  let html = `<div class="filter-item ${allActive ? 'active' : ''}" onclick="setCat(null)">
       <span>Alle categorieën</span><span class="count">${products.length}</span></div>`;

  for (const c of cats) {
    const isOpen = activeCat === c;
    const chev = isOpen ? '▾' : '▸';
    html += `<div class="filter-item ${isOpen && !activeSub ? 'active' : ''}"
       onclick="setCat(${JSON.stringify(c).replace(/"/g, '&quot;')})">
       <span><span class="chev">${chev}</span> ${esc(c)}</span>
       <span class="count">${counts[c]}</span></div>`;
    // subcategorieën alleen tonen als deze hoofdcat actief is
    if (isOpen && subCounts[c]) {
      const subs = Object.keys(subCounts[c]).sort();
      for (const s of subs) {
        html += `<div class="filter-item sub ${activeSub === s ? 'active' : ''}"
           onclick="event.stopPropagation(); setSub(${JSON.stringify(s).replace(/"/g, '&quot;')})">
           <span>${esc(s)}</span>
           <span class="count">${subCounts[c][s]}</span></div>`;
      }
    }
  }
  document.getElementById('catfilters').innerHTML = html;
}
function setCat(c) {
  // Klik op reeds-actieve hoofdcat = deselecteren (inklappen)
  if (activeCat === c) { activeCat = null; activeSub = null; }
  else { activeCat = c; activeSub = null; }
  switchView('products'); buildSidebar(); render();
}
function setSub(s) {
  activeSub = (activeSub === s) ? null : s;
  switchView('products'); buildSidebar(); render();
}
function setSoort(s) { activeSoort = s; switchView('products'); buildSidebar(); render(); }
function setCheck(key) {
  checkFilter = (checkFilter === key) ? null : key;
  switchView('products'); buildSidebar(); render();
}

function switchView(v) {
  currentView = v;
  document.querySelectorAll('.nav-item').forEach(b =>
    b.classList.toggle('active', b.dataset.view === v));
  document.getElementById('side-quality').style.display = v === 'products' ? '' : 'none';
  document.getElementById('side-soort').style.display = v === 'products' ? '' : 'none';
  document.getElementById('side-cats').style.display = v === 'products' ? '' : 'none';
  document.getElementById('searchwrap').style.visibility = v === 'users' ? 'hidden' : 'visible';
  render();
}

/* ─────────── Render dispatcher ─────────── */
function render() {
  if (currentView === 'products') renderProducts();
  else if (currentView === 'audit') renderAudit();
  else if (currentView === 'users') renderUsers();
}

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Waarde veilig als JS-argument in een onclick-attribuut zetten
// (backslashes en aanhalingstekens in bv. gebruikersnamen breken anders de knop).
function jsArg(s) {
  return esc(JSON.stringify(String(s ?? "")));
}

/* ─────────── Producten ─────────── */
function filtered() {
  const q = document.getElementById('search').value.toLowerCase().trim();
  return products.filter(p => {
    if (checkFilter === 'all' && !needsCheck(p)) return false;
    if (checkFilter === 'nofoto' && !hasNoFoto(p)) return false;
    if (checkFilter === 'noformaat' && !hasNoFormaat(p)) return false;
    if (checkFilter === 'opmerking' && !p.Controleren) return false;
    if (activeCat && p.Categorie !== activeCat) return false;
    if (activeSub && p.Subcategorie !== activeSub) return false;
    if (activeSoort === '__leeg__' && p.Productsoort) return false;
    if (activeSoort && activeSoort !== '__leeg__' && p.Productsoort !== activeSoort) return false;
    if (!q) return true;
    return FIELDS.some(f => String(p[f] || '').toLowerCase().includes(q));
  });
}

function renderProducts() {
  const list = filtered();
  const c = document.getElementById('content');
  const toolbar = `
    <div class="toolbar">
      <span class="result-count"><b>${list.length}</b> producten</span>
      <span class="spacer"></span>
      <div class="viewtoggle">
        <button class="${displayMode === 'grid' ? 'active' : ''}" onclick="setMode('grid')">Kaarten</button>
        <button class="${displayMode === 'table' ? 'active' : ''}" onclick="setMode('table')">Tabel</button>
      </div>
    </div>`;
  if (!list.length) {
    c.innerHTML = toolbar + `<div class="empty"><div class="big">Geen producten gevonden</div>Pas je zoekopdracht of filter aan.</div>`;
    return;
  }
  c.innerHTML = toolbar + (displayMode === 'grid'
    ? `<div class="grid">${list.map(cardHTML).join('')}</div>`
    : tableHTML(list));
}
function setMode(m) { displayMode = m; render(); }

function swatches(codes) {
  if (!codes) return '';
  // K-codes = kunststofkleur (kleur uit COLORMAP); C-codes = webbingkleur (neutraal bolletje).
  const list = codes.split(',').map(s => s.trim()).filter(Boolean);
  const shown = list.slice(0, 10);
  let html = shown.map(c =>
    `<span class="swatch" title="${esc(c)}" style="background:${COLORMAP[c.replace(/^K/, '')] || '#d5dade'}"></span>`).join('');
  if (list.length > shown.length) html += `<span class="swatch more">+${list.length - shown.length}</span>`;
  return `<div class="card-colors">${html}</div>`;
}

function cardHTML(p) {
  const flags = [];
  if (p.Productsoort) flags.push(`<span class="chip soort">${esc(p.Productsoort)}</span>`);
  if (p.Inhoud) flags.push(`<span class="chip">${esc(p.Inhoud)}</span>`);
  if (p['Gewicht (gr)']) flags.push(`<span class="chip">${esc(p['Gewicht (gr)'])} gr</span>`);
  if (p.MOQ) flags.push(`<span class="chip">MOQ ${esc(p.MOQ)}</span>`);
  if (p.Personaliseerbaar) flags.push(`<span class="chip lime">bedrukbaar</span>`);
  const reasons = checkReasons(p);
  if (reasons.length) flags.push(`<span class="chip warn" title="${esc(reasons.join(' • '))}">⚠ controleren</span>`);
  const img = p.thumbnail
    ? `<img src="/thumbs/400/${esc(p.thumbnail)}" loading="lazy" decoding="async" alt="">` +
      (p.image_count > 1 ? `<span class="imgcount">${p.image_count} foto's</span>` : '')
    : `<span class="nophoto">geen foto</span>`;
  return `<div class="card" onclick="openDrawer(${jsArg(p.Artikelnummer)})">
    <div class="card-img">${img}</div>
    <div class="card-body">
      <div class="card-code">${esc(p.Artikelnummer)}</div>
      <div class="card-name">${esc(p['Naam EN'] || p['Naam NL'] || '—')}</div>
      ${swatches(p['Beschikbare kleurcodes'])}
      <div class="card-meta">${flags.join('')}</div>
    </div></div>`;
}

function tableHTML(list) {
  const cols = ['Artikelnummer', 'Naam EN', 'Categorie', 'Productsoort', 'Lengte (cm)', 'Breedte (cm)',
    'Hoogte (cm)', 'Gewicht (gr)', 'Inhoud', 'Per doos', 'Per pallet', 'MOQ'];
  return `<div class="tablewrap"><table><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>` +
    list.map(p => `<tr onclick="openDrawer(${jsArg(p.Artikelnummer)})">` +
      cols.map(c => {
        let v = esc(p[c] || '');
        if (c === 'Artikelnummer') {
          const reasons = checkReasons(p);
          return `<td class="code">${reasons.length ? '<span class="warndot" title="' + esc(reasons.join(' • ')) + '"></span>' : ''}${v}</td>`;
        }
        return `<td>${v}</td>`;
      }).join('') + `</tr>`).join('') + `</tbody></table></div>`;
}

/* ─────────── Drawer ─────────── */
async function openDrawer(code) {
  editingCode = code;
  const p = await api(`/api/products/${encodeURIComponent(code)}`);
  const d = document.getElementById('drawer');
  d.innerHTML = drawerHTML(p);
  document.getElementById('overlay').classList.add('open');
  d.classList.add('open');
}

function fld(p, key, opts = {}) {
  const v = p[key] || '';
  const dis = CAN_EDIT ? '' : 'disabled';
  const inner = opts.area
    ? `<textarea data-f="${esc(key)}" ${dis}>${esc(v)}</textarea>`
    : opts.select
      ? `<select data-f="${esc(key)}" ${dis}>${opts.select.map(o =>
          `<option ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`
      : `<input data-f="${esc(key)}" value="${esc(v)}" ${dis}>`;
  return `<div class="field"><label>${esc(opts.label || key)}</label>${inner}</div>`;
}

function drawerHTML(p) {
  const photoZone = `
    <div class="photo-zone" id="photozone">
      ${CAN_EDIT ? `
      <label class="photo-add">
        <svg width="16" height="16" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>
        Foto's toevoegen of hierheen slepen
        <input type="file" accept="image/*" multiple style="display:none" onchange="handleFiles(this.files)">
      </label>` : `<span style="font-size:12px;color:var(--ink-soft)">Foto's</span>`}
      <div class="photo-grid" id="photogrid">${photosHTML(p.images || [])}</div>
    </div>`;

  const autoReasons = [];
  const hasDim = DIMENSION_FIELDS.some(f => String(p[f] || '').trim());
  if (!hasDim) autoReasons.push('geen formaat-informatie');
  if (!p.image_count) autoReasons.push('geen foto');
  const checkNote = (p.Controleren || autoReasons.length) ? `
    <div class="checknote"><b>⚠ Controle nodig</b>
    ${p.Controleren ? esc(p.Controleren) : ''}
    ${autoReasons.length ? `<div class="auto-reasons">Automatisch gesignaleerd: ${autoReasons.join(', ')}. Dit verdwijnt zodra ${autoReasons.length > 1 ? 'deze zijn' : 'dit is'} aangevuld.</div>` : ''}
    ${p.Controleren && CAN_EDIT ? '<div class="auto-reasons">Maak het veld "Controle-opmerking" onderaan leeg zodra de opmerking is afgehandeld.</div>' : ''}
    </div>` : '';

  return `
  <div class="drawer-head">
    <div>
      <div class="code">${esc(p.Artikelnummer)}${p.Oud_Artikelnummer ? ' · voorheen ' + esc(p.Oud_Artikelnummer) : ''}</div>
      <h2>${esc(p['Naam EN'] || p['Naam NL'] || 'Nieuw product')}</h2>
      <div class="meta">Laatst gewijzigd ${esc(p.updated_at || '—')} door ${esc(p.updated_by || '—')}</div>
    </div>
    <button class="x" onclick="closeDrawer()">×</button>
  </div>
  <div class="drawer-body">
    ${checkNote}
    ${photoZone}

    <fieldset><legend>Identificatie</legend>
      ${fld(p, 'Artikelnummer')}
      <div class="grid2">${fld(p, 'Categorie')}${fld(p, 'Subcategorie')}</div>
      <div class="grid2">
        ${fld(p, 'Oud_Artikelnummer', {label: 'Oud artikelnummer'})}
        ${fld(p, 'Productsoort', {select: PRODUCTSOORTEN})}
      </div>
    </fieldset>

    <fieldset><legend>Naam &amp; omschrijving</legend>
      <div class="grid2">${fld(p, 'Naam EN')}${fld(p, 'Naam NL')}</div>
      ${fld(p, 'Omschrijving EN', {area: true})}
      ${fld(p, 'Omschrijving NL', {area: true})}
    </fieldset>

    <fieldset><legend>Afmetingen</legend>
      <div class="dim-row">
        ${fld(p, 'Lengte (cm)', {label: 'Lengte'})}
        ${fld(p, 'Breedte (cm)', {label: 'Breedte'})}
        ${fld(p, 'Hoogte (cm)', {label: 'Hoogte'})}
        ${fld(p, 'Diameter (cm)', {label: 'Ø'})}
        ${fld(p, 'Diepte (cm)', {label: 'Diepte'})}
      </div>
      <div class="grid3" style="margin-top:10px">
        ${fld(p, 'Gewicht (gr)', {label: 'Gewicht (gr)'})}
        ${fld(p, 'Inhoud')}
        ${fld(p, 'Gram per meter', {label: 'Gram/meter'})}
      </div>
    </fieldset>

    <fieldset><legend>Verpakking &amp; logistiek</legend>
      <div class="grid3">
        ${fld(p, 'Per pallet')}
        ${fld(p, 'Per doos')}
        ${fld(p, 'MOQ')}
      </div>
    </fieldset>

    <fieldset><legend>Eigenschappen</legend>
      <div class="grid2">
        ${fld(p, 'Personaliseerbaar', {select: ['', 'Ja', 'Nee']})}
        ${fld(p, 'Materiaal')}
      </div>
      ${fld(p, 'Beschikbare kleurcodes', {label: 'Kleurcodes (komma-gescheiden, bv. K103, K503)'})}
      <div class="grid2">
        ${fld(p, 'Variaties')}
        ${fld(p, 'Maatvoering')}
      </div>
      ${fld(p, 'Catalogus pagina', {label: 'Cataloguspagina'})}
      ${fld(p, 'Controleren', {label: 'Controle-opmerking (leeg = gecontroleerd)'})}
    </fieldset>
  </div>
  <div class="drawer-foot">
    ${CAN_EDIT ? `<button class="btn primary" onclick="saveDrawer()">Wijzigingen opslaan</button>` : ''}
    <button class="btn light" onclick="closeDrawer()">${CAN_EDIT ? 'Annuleren' : 'Sluiten'}</button>
    <span class="spacer"></span>
    ${ROLE === 'admin' ? `<button class="btn danger" onclick="deleteProduct()">Verwijderen</button>` : ''}
  </div>`;
}

function photosHTML(images) {
  return images.map(im => `
    <div class="photo-thumb">
      <a href="/uploads/${esc(im.filename)}" target="_blank" title="${esc(im.original_name || '')} (origineel openen)">
        <img src="/thumbs/400/${esc(im.filename)}" loading="lazy" decoding="async" alt="${esc(im.original_name || '')}"></a>
      ${CAN_EDIT ? `<button onclick="deletePhoto(${im.id})" title="Verwijderen">×</button>` : ''}
    </div>`).join('');
}

async function refreshPhotos() {
  const p = await api(`/api/products/${encodeURIComponent(editingCode)}`);
  const grid = document.getElementById('photogrid');
  if (grid) grid.innerHTML = photosHTML(p.images || []);
}

async function handleFiles(files) {
  if (!files.length) return;
  const fd = new FormData();
  for (const f of files) fd.append('images', f);
  try {
    await api(`/api/products/${encodeURIComponent(editingCode)}/images`, {method: 'POST', body: fd});
    await refreshPhotos();
    products = await api('/api/products');
    buildSidebar(); updateStats();
    if (currentView === 'products') renderProducts();
    toast('Foto toegevoegd');
  } catch (e) { toast(e.message, true); }
}

async function deletePhoto(id) {
  try {
    await api(`/api/images/${id}`, {method: 'DELETE'});
    await refreshPhotos();
    products = await api('/api/products');
    if (currentView === 'products') renderProducts();
    toast('Foto verwijderd');
  } catch (e) { toast(e.message, true); }
}

async function saveDrawer() {
  const body = {};
  document.querySelectorAll('#drawer [data-f]').forEach(el => body[el.dataset.f] = el.value);
  try {
    const r = await api(`/api/products/${encodeURIComponent(editingCode)}`, {
      method: 'PUT', body: JSON.stringify(body)});
    await reload();
    closeDrawer();
    toast(r.changes ? `${r.changes} veld(en) opgeslagen` : 'Geen wijzigingen');
  } catch (e) { toast(e.message, true); }
}

async function deleteProduct() {
  if (!confirm(`Product ${editingCode} definitief verwijderen (inclusief foto's)?`)) return;
  try {
    await api(`/api/products/${encodeURIComponent(editingCode)}`, {method: 'DELETE'});
    await reload();
    closeDrawer();
    toast('Product verwijderd');
  } catch (e) { toast(e.message, true); }
}

/* ─────────── Import ─────────── */
let importFile = null;

function openImport() {
  importFile = null;
  document.getElementById('filename').textContent = 'geen bestand gekozen';
  document.getElementById('importstep1').style.display = '';
  document.getElementById('importstep2').style.display = 'none';
  document.getElementById('importbtn').disabled = true;
  document.getElementById('importbtn').textContent = 'Importeren';
  document.getElementById('importmodal').classList.add('open');
}

function closeImport() {
  document.getElementById('importmodal').classList.remove('open');
  importFile = null;
}

async function pickedFile(f) {
  if (!f) return;
  importFile = f;
  document.getElementById('filename').textContent = f.name + ' (' + Math.round(f.size/1024) + ' KB)';
  // Direct een preview ophalen
  const fd = new FormData();
  fd.append('file', f);
  try {
    const preview = await api('/api/import/preview', {method: 'POST', body: fd});
    renderImportPreview(preview);
    document.getElementById('importstep1').style.display = 'none';
    document.getElementById('importstep2').style.display = '';
    document.getElementById('importbtn').disabled = false;
  } catch (e) {
    toast(e.message, true);
    importFile = null;
    document.getElementById('filename').textContent = 'geen bestand gekozen';
  }
}

function renderImportPreview(p) {
  const matched = Object.entries(p.matched);
  const cols = matched.map(([col, field]) =>
    `<span class="kol" title="Herkend als ${esc(field)}">${esc(col)} → ${esc(field)}</span>`).join(' ');
  const skipped = p.unmatched.map(c =>
    `<span class="kol skip" title="Niet herkend, wordt overgeslagen">${esc(c)}</span>`).join(' ');

  const rows = p.voorbeeld.map(v => {
    const badge = v._status === 'nieuw'
      ? '<span class="badge n">nieuw</span>'
      : '<span class="badge u">update</span>';
    const velden = Object.entries(v)
      .filter(([k]) => k !== 'Artikelnummer' && k !== '_status')
      .slice(0, 6)
      .map(([k, val]) => `<div class="rijveld"><b>${esc(k)}:</b> ${esc(val)}</div>`)
      .join('');
    return `<div class="rij"><div class="rijkop">${esc(v.Artikelnummer)} ${badge}</div>${velden}</div>`;
  }).join('');

  document.getElementById('preview_content').innerHTML = `
    <div class="preview-stats">
      <div class="preview-stat update"><b>${p.te_updaten}</b><span>bij te werken</span></div>
      <div class="preview-stat nieuw"><b>${p.toe_te_voegen}</b><span>nieuw</span></div>
      <div class="preview-stat"><b>${p.totaal_rijen}</b><span>totaal in bestand</span></div>
    </div>
    <div class="preview-cols">
      <b>Herkende kolommen (${matched.length}):</b><br>${cols || '<i>geen</i>'}
      ${skipped ? `<br><br><b>Overgeslagen kolommen (${p.unmatched.length}):</b><br>${skipped}` : ''}
    </div>
    <b style="font-size:12px; color: var(--slate)">Voorbeeld (eerste ${p.voorbeeld.length} rijen):</b>
    <div class="preview-rows">${rows || '<i>geen rijen</i>'}</div>
    ${p.lege_regels ? `<div style="margin-top:10px; font-size:12px; color: var(--ink-soft)">${p.lege_regels} lege regel(s) worden overgeslagen.</div>` : ''}
  `;
}

async function commitImport() {
  if (!importFile) return;
  const btn = document.getElementById('importbtn');
  btn.disabled = true;
  btn.textContent = 'Bezig met importeren…';
  const fd = new FormData();
  fd.append('file', importFile);
  try {
    const r = await api('/api/import/commit', {method: 'POST', body: fd});
    closeImport();
    await reload();
    toast(`Import klaar: ${r.geupdatet} bijgewerkt, ${r.nieuw} nieuw`);
  } catch (e) {
    toast(e.message, true);
    btn.disabled = false;
    btn.textContent = 'Importeren';
  }
}

function closeDrawer() {
  document.getElementById('overlay').classList.remove('open');
  document.getElementById('drawer').classList.remove('open');
  editingCode = null;
}

/* drag & drop foto's */
document.addEventListener('dragover', e => {
  if (editingCode && CAN_EDIT) {
    e.preventDefault();
    const z = document.getElementById('photozone');
    if (z) z.classList.add('drag');
  }
});
document.addEventListener('dragleave', () => {
  const z = document.getElementById('photozone');
  if (z) z.classList.remove('drag');
});
document.addEventListener('drop', e => {
  const z = document.getElementById('photozone');
  if (z && editingCode && CAN_EDIT) {
    e.preventDefault();
    z.classList.remove('drag');
    handleFiles(e.dataTransfer.files);
  }
});

/* ─────────── Audit view ─────────── */
async function renderAudit() {
  const q = document.getElementById('search').value.trim();
  const rows = await api('/api/audit' + (q ? '?q=' + encodeURIComponent(q) : ''));
  const c = document.getElementById('content');
  if (!rows.length) {
    c.innerHTML = `<div class="empty"><div class="big">Nog geen wijzigingen</div></div>`;
    return;
  }
  c.innerHTML = `
    <div class="toolbar"><span class="result-count"><b>${rows.length}</b> logregels (nieuwste eerst)</span></div>
    <div class="tablewrap"><table class="audit-table"><thead><tr>
      <th>Tijdstip</th><th>Gebruiker</th><th>Actie</th><th>Product</th><th>Veld</th><th>Wijziging</th>
    </tr></thead><tbody>` +
    rows.map(r => `<tr style="cursor:default">
      <td style="font-variant-numeric:tabular-nums">${esc(r.ts.replace('T', ' '))}</td>
      <td><span class="pill">${esc(r.username)}</span></td>
      <td>${esc(r.action)}</td>
      <td class="code">${esc(r.product_code || '')}</td>
      <td>${esc(r.field || '')}</td>
      <td class="diff">${r.field
        ? `<span class="old">${esc(trunc(r.old_value))}</span><span class="new">${esc(trunc(r.new_value))}</span>`
        : ''}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}
function trunc(s) { s = String(s ?? ''); return s.length > 90 ? s.slice(0, 88) + '…' : s; }

/* ─────────── Users view ─────────── */
async function renderUsers() {
  const users = await api('/api/users');
  const c = document.getElementById('content');
  c.innerHTML = `
    <div class="panelbox">
      <h2>Nieuwe gebruiker aanmaken</h2>
      <div class="userform">
        <div class="field"><label>Gebruikersnaam</label><input id="nu-name"></div>
        <div class="field"><label>Wachtwoord (min. 6 tekens)</label><input id="nu-pass" type="password"></div>
        <div class="field"><label>Rol</label>
          <select id="nu-role">
            <option value="viewer">Viewer — alleen inzien</option>
            <option value="editor">Editor — mag bewerken</option>
            <option value="admin">Admin — volledig beheer</option>
          </select></div>
        <button class="btn primary" onclick="createUser()">Aanmaken</button>
      </div>
    </div>
    <div class="panelbox">
      <h2>Gebruikers (${users.length})</h2>
      <div class="tablewrap" style="box-shadow:none;border:none"><table><thead><tr>
        <th>Gebruikersnaam</th><th>Rol</th><th>Aangemaakt</th><th>Door</th><th style="width:220px">Acties</th>
      </tr></thead><tbody>` +
      users.map(u => `<tr style="cursor:default">
        <td><b>${esc(u.username)}</b>${u.username === USER ? ' <span style="color:var(--ink-soft);font-size:11px">(jij)</span>' : ''}</td>
        <td><span class="pill ${esc(u.role)}">${esc(u.role)}</span></td>
        <td>${esc((u.created_at || '').replace('T', ' '))}</td>
        <td>${esc(u.created_by || '')}</td>
        <td>
          <button class="btn light" style="padding:5px 10px;font-size:12px" onclick="changeRole(${u.id}, ${jsArg(u.role)})">Rol</button>
          <button class="btn light" style="padding:5px 10px;font-size:12px" onclick="resetPass(${u.id}, ${jsArg(u.username)})">Wachtwoord</button>
          ${u.username !== USER ? `<button class="btn danger" style="padding:5px 10px;font-size:12px" onclick="deleteUser(${u.id}, ${jsArg(u.username)})">Verwijderen</button>` : ''}
        </td>
      </tr>`).join('') + `</tbody></table></div>
    </div>`;
}

async function createUser() {
  const username = document.getElementById('nu-name').value.trim();
  const password = document.getElementById('nu-pass').value;
  const role = document.getElementById('nu-role').value;
  try {
    await api('/api/users', {method: 'POST', body: JSON.stringify({username, password, role})});
    toast(`Gebruiker ${username} aangemaakt`);
    renderUsers();
  } catch (e) { toast(e.message, true); }
}

async function changeRole(id, current) {
  const role = prompt(`Nieuwe rol (admin / editor / viewer):`, current);
  if (!role || role === current) return;
  try {
    await api(`/api/users/${id}`, {method: 'PUT', body: JSON.stringify({role: role.trim()})});
    toast('Rol gewijzigd');
    renderUsers();
  } catch (e) { toast(e.message, true); }
}

async function resetPass(id, username) {
  const password = prompt(`Nieuw wachtwoord voor ${username} (min. 6 tekens):`);
  if (!password) return;
  try {
    await api(`/api/users/${id}`, {method: 'PUT', body: JSON.stringify({password})});
    toast('Wachtwoord gewijzigd');
  } catch (e) { toast(e.message, true); }
}

async function deleteUser(id, username) {
  if (!confirm(`Gebruiker ${username} verwijderen?`)) return;
  try {
    await api(`/api/users/${id}`, {method: 'DELETE'});
    toast('Gebruiker verwijderd');
    renderUsers();
  } catch (e) { toast(e.message, true); }
}

/* ─────────── Diversen ─────────── */
async function logout() {
  await api('/api/logout', {method: 'POST'});
  location.href = '/login';
}

let toastTimer;
function toast(msg, isErr = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.toggle('err', isErr);
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
}

init();
