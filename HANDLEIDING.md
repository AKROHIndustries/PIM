# AKROH PIM — Handleiding

Product Information Management systeem voor AKROH Industries.
Eén plek voor alle productinformatie, afbeeldingen en exports.

---

## Snel starten (lokaal)

Vereist: Python 3.9 of hoger.

```
cd akroh-pim
pip install -r requirements.txt
python app.py
```

Open daarna **http://localhost:5000** in je browser.

**Standaard inloggegevens:**

| Gebruikersnaam | Wachtwoord | Rol |
|---|---|---|
| admin | akroh2026 | admin |

> **Wijzig dit wachtwoord direct na de eerste login** via Gebruikers → Wachtwoord.

Bij de eerste start wordt automatisch:
- de database `pim.db` aangemaakt (SQLite — één bestand, geen aparte databaseserver nodig)
- alle producten geladen uit `seed_data.json`
- het admin-account aangemaakt

---

## Je hoeft dit maar één keer te installeren

Zodra je de map `akroh-pim` op een vaste plek hebt gezet (bv. in je
Documenten-map) en één keer `pip install -r requirements.txt` hebt gedraaid,
is installeren klaar. **Daarna hoef je nooit meer te downloaden of installeren.**

Alles wat je invoert blijft bewaard in twee plekken binnen de map:
- `pim.db` — alle producten, wijzigingen, gebruikers
- `uploads/` — alle foto's

Om te werken start je voortaan alleen nog:

```
cd pad/naar/akroh-pim
python app.py
```

en open je http://localhost:5000. Sluit je de terminal, dan stopt de server,
maar je gegevens blijven staan — de volgende keer start je gewoon opnieuw en
alles is er nog.

> **Belangrijk:** als je een nieuwe versie van het systeem zou downloaden,
> zet dan je bestaande `pim.db` en `uploads/` in de nieuwe map, anders begin
> je met de standaardgegevens. Zolang je in dezelfde map blijft werken, is dit
> nooit een probleem.

### Nog makkelijker starten (optioneel)

- **Windows:** dubbelklik op `start_windows.bat`
- **Mac/Linux:** dubbelklik op `start.command` (of draai `./start.sh` in de terminal)

Deze startbestanden doen hetzelfde als `python app.py`, maar dan met een
dubbelklik.

---

## Rollen

| Rol | Rechten |
|---|---|
| **admin** | Alles: producten bewerken/verwijderen, gebruikers beheren, wijzigingslog inzien |
| **editor** | Producten bewerken en foto's toevoegen |
| **viewer** | Alleen inzien en exporteren |

Gebruikers aanmaken/beheren: log in als admin → **Gebruikers** in het menu.

## Wijzigingslog (audit)

Elke wijziging wordt vastgelegd: wie, wanneer, welk product, welk veld,
oude waarde → nieuwe waarde. In te zien als admin via **Wijzigingslog**.
Zoek daar op artikelnummer of gebruikersnaam via de zoekbalk bovenin.

## Foto's

Open een product → sleep foto's in het vak bovenaan (of klik op
"Foto's toevoegen"). Foto's worden opgeslagen in de map `uploads/`.
De eerste foto verschijnt als thumbnail op de productkaart.

Voor de snelheid maakt het PIM automatisch kleine voorbeeldjes (400 px WebP)
in de map `thumbs/`. De kaarten en het fotovak laden die voorbeeldjes; klik op
een foto om het origineel te openen. De map `thumbs/` mag je altijd weggooien,
die wordt vanzelf opnieuw gevuld.

## Controle-vlaggen

Producten waarvan de data mogelijk onvolledig of onzeker is dragen een
⚠-markering. Filter erop via **⚠ Te controleren** in de zijbalk.
Na controle: open het product en maak het veld
"Controle-opmerking" leeg → de vlag verdwijnt.

## Producten importeren (uit TimeLine of ERP)

Rechtsboven staat een **Importeren**-knop (alleen zichtbaar voor admins). Klik
erop en kies een export uit TimeLine of een ander ERP-systeem.

**Ondersteunde bestanden**: `.xlsx` (Excel), `.csv` of `.tsv`.
**Enige vereiste kolom**: een kolom met het artikelnummer (herkend als
`Artikelnr`, `Artikelnummer`, `SKU`, `Code`, enz.).

**Herkende kolommen**: Naam EN, Naam NL, Omschrijving EN/NL, Categorie,
Subcategorie, Productsoort, Lengte, Breedte, Hoogte, Diameter, Diepte,
Gewicht, Gram per meter, Inhoud, Maatvoering, Per pallet, Per doos, MOQ,
Personaliseerbaar, Beschikbare kleurcodes, Variaties, Materiaal,
Catalogus pagina, Oud artikelnummer, Controleren.

Kolomnamen mogen in het Nederlands of Engels, met of zonder hoofdletters
of underscores. Onbekende kolommen worden overgeslagen.

**Werkwijze** (dit heb je zelf bepaald):
- **Bestaande artikelen** → ERP is leidend: velden uit het bestand overschrijven
  wat er in het PIM staat.
- **Nieuwe artikelen** → worden aangemaakt in het PIM.
- **PIM-artikelen die niet in het bestand staan** → blijven ongewijzigd (nog
  niet in TimeLine ingevoerd).

Alle wijzigingen komen in de Wijzigingslog te staan. Voor elke wijziging wordt
zichtbaar wat de oude en nieuwe waarde was.

## Foto's in bulk importeren

Losstaande foto-import blijft mogelijk: heb je een map of zip vol
productfoto's waarvan de bestandsnaam met het artikelnummer begint
(bv. `B01081-C005A040-01-....webp`)? Koppel ze in één keer met:

```
python scripts/import_fotos.py pad/naar/fotos.zip
```

Slaat foto's over die al gekoppeld zijn. Foto's van artikelnummers die nog
niet in het PIM staan worden overgeslagen en aan het eind opgesomd.

## Catalogusfoto's (PSD/PNG/JPG) importeren

Zet de beelden uit de catalogusmap (InDesign `Links`) om naar WebP en koppel
ze aan de producten:

```
python scripts/import_catalogus_fotos.py "T:/Catalogue/Catalogus 2026"   # stap 1: omzetten + plan, wijzigt niets
python scripts/import_catalogus_fotos.py --uitvoeren                     # stap 2: koppelen + beeldbank-export
```

- Koppelen gaat op artikelnummer in de bestandsnaam (oud `399xxx` of nieuw `B01234`);
  bestanden zonder nummer kun je toevoegen aan `HANDMATIG` in het script.
- Namen volgen de AKROH-structuur: `B01081-C005A040-W001` (webbing),
  `B02005-K504-S001` (kunststof), `D06089-P001` (inkoop). Zie `scripts/fotos_conventie.py`.
- Effen achtergronden (ook rode hulplagen in PSD's) worden transparant;
  sfeerfoto's en close-ups blijven ongewijzigd.
- Rapport: `rapporten/rapport_catalogus_fotos.txt`; export voor de beeldbank:
  `export_beeldbank/catalogus_2026/` (niet in Git).
- Alle foto's in het PIM vrijstaand maken: `python scripts/import_catalogus_fotos.py --vrijstaand`.
- Alleen de beeldbank-export opnieuw maken: `python scripts/import_catalogus_fotos.py --export`.

Vereist de extra pakketten uit `requirements.txt` (pillow, psd-tools, numpy, scipy).

## Exporteren

Knop **Exporteren** rechtsboven:
- **CSV** — puntkomma-gescheiden, UTF-8 met BOM (direct te openen in Excel,
  geschikt voor website/ERP-import)
- **JSON** — inclusief de bestandsnamen van de afbeeldingen per product

---

## Op de AKROH-server zetten

1. Kopieer de map `PIM/` naar de server (inclusief `pim.db` en `uploads/`
   als je de lokaal ingevoerde data wilt meenemen).
2. Installeer Python 3.9+ en `pip install -r requirements.txt`.
3. **Zet een geheime sleutel** (voor veilige sessies):
   ```
   export PIM_SECRET="een-lange-willekeurige-tekst"
   ```
4. Voor productie draai je de app achter een echte WSGI-server, bijvoorbeeld:
   ```
   pip install waitress
   python -c "from waitress import serve; from app import app, init_db; init_db(); serve(app, host='0.0.0.0', port=5000)"
   ```
5. Zet er eventueel een reverse proxy (nginx/Apache) met HTTPS voor.

### Back-up

Alles staat in twee plekken:
- `pim.db` — alle productdata, gebruikers en de wijzigingslog
- `uploads/` — alle afbeeldingen

Kopieer die twee regelmatig en je hebt een volledige back-up.

De scripts maken zelf ook een kopie van `pim.db` voordat ze iets wijzigen;
die staan in `backups/` (niet in Git).

---

## Bestandsoverzicht

```
PIM/
├── app.py              # de server (Flask)
├── seed_data.json      # startdata (alleen gebruikt bij eerste start)
├── requirements.txt
├── static/             # css + javascript
├── templates/          # login- en dashboardpagina
├── scripts/            # hulpscripts (foto's importeren, vrijstaand maken)
│   ├── pim_common.py   # gedeelde paden, back-up en wijzigingslog
│   └── eenmalig/       # scripts die al gedraaid zijn (ter naslag)
├── archief/            # oude master-Excel en exports
├── rapporten/          # verslagen van de scripts
│
│   -- niet in Git --
├── pim.db              # database (ontstaat bij eerste start)
├── uploads/            # productfoto's (originelen)
├── thumbs/             # automatische voorbeeldjes (mag weg)
├── backups/            # automatische back-ups van pim.db
├── bronnen/            # brondata (prijslijst, oude website, omnummering)
└── export_beeldbank/   # exports voor de beeldbank
```
