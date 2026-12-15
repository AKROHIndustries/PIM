"""
Schoont de afgekorte TimeLine-namen (max. 40 tekens) op tot leesbare
Naam NL + Naam EN, in de stijl van de bestaande PIM-namen (geen kleur in de
naam; kleuren staan in "Beschikbare kleurcodes").

- Alleen producten uit de lijst hieronder, en alleen als Naam EN nog leeg is
  (wat iemand al handmatig heeft ingevuld wordt nooit overschreven).
- De oorspronkelijke TimeLine-naam komt in "Controleren", zodat het product
  in "Te controleren" verschijnt en er niets verloren gaat.
- Elke wijziging komt in de Wijzigingslog als gebruiker "naam-opschoning".
- Vooraf wordt een back-up van pim.db gemaakt.

Gebruik:
    python schoon_namen_op.py               # proefrun, wijzigt niets
    python schoon_namen_op.py --uitvoeren   # echt doorvoeren
"""
import os
import sqlite3
import sys
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # de PIM-map
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pim_common as pc  # noqa: E402
DB = os.path.join(BASE, 'pim.db')
GEBRUIKER = 'naam-opschoning'

# artikelnummer | Naam NL | Naam EN | (optioneel) twijfelpunt
NAMEN = """
B01651|Halsband voor kalf 40 mm met gesp, lus en extra schalmen|Collar for calf 40 mm with buckle, loop and extra chain links|
B02003|Halsband met rolgesp, ogen en passant 40 mm|Collar with roll buckle, eyelets and belt keeper 40 mm|
B02005|Topnummer onbedrukt, 25 stuks per zak|Top number blank, 25 pieces per bag|"Blauw Lasergrijs" uit de naam weggelaten
B02008|Halsband met doorngesp en ovale schalm 40 mm|Collar with thorn buckle and oval link 40 mm|aanname: 399862 = ovale schalm
B02024|Topnummer 02 onbedrukt, gedraaid, 25 stuks|Top number 02 blank, rotated, 25 pieces|
B02207|Halsband met ovale schalm 38 mm|Collar with oval link 38 mm|
B02247|Halsband met rolgesp en O-ring 40 mm|Collar with roll buckle and O-ring 40 mm|
B02434|Halsband met doorngesp, versterkt met leer 35 mm|Collar with thorn buckle, leather reinforced 35 mm|
B02451|Halsband 26 mm met D-ring en 3 gespen|Collar 26 mm with D-ring and 3 buckles|
B02452|Halsband met kunststof gesp en gewicht (Urban)|Collar with plastic buckle and weight (Urban)|
B02552|Halsband met ovale schalm en passant 01, 40 mm|Collar with oval link and belt keeper 01, 40 mm|betekenis "01Ful02" onbekend
B02561|Halsband met doorngesp en passant 40 mm|Collar with thorn buckle and belt keeper 40 mm|
B02562|Halsband met doorngesp en O-ring, versterkt met nylon 40 mm|Collar with thorn buckle and O-ring, nylon reinforced 40 mm|
B02563|Halsband met doorngesp, ring en passant, versterkt met nylon 40 mm|Collar with thorn buckle, ring and belt keeper, nylon reinforced 40 mm|
B02564|Halsband met ovale gesp, passant en ovale ring 40 mm|Collar with oval buckle, belt keeper and oval ring 40 mm|
B02565|Halsband met O-ring, passant en aanbindband 40 mm|Collar with O-ring, belt keeper and down part 40 mm|
B02566|Halsband met passant 01|Collar with belt keeper 01|onderdelen 399858 en 399882 onbekend
B02574|Halsband dubbellaags webbing met leren passant 50 mm|Collar double layer webbing with leather belt keeper 50 mm|
B02582|Halsband met ovale schalm|Collar with oval link|
B02606|Halsband met rolgesp, dubbele D-ring en extra O-ring 50 mm|Collar with roll buckle, double D-ring and extra O-ring 50 mm|
B02636|Halsband met ovale gesp en passant 40 mm|Collar with oval buckle and belt keeper 40 mm|
B02675|Halsband met rolgesp en ovale schalm, versterkt met leer|Collar with roll buckle and oval link, leather reinforced|
B02810|Halsband met ovale gesp en passant 40 mm|Collar with oval buckle and belt keeper 40 mm|TimeLine zegt "4mm", aangenomen 40 mm; "Ful02" onbekend
B02811|Halsband met knelgesp en 2 passanten 40 mm|Collar with clamp buckle and 2 belt keepers 40 mm|
B02820|Halsband met schalmgesp|Collar with link buckle|
B04517|Halsband met doorngesp 35 mm|Collar with thorn buckle 35 mm|
B04785|Bovenband voor halsband|Upper collar strap|betekenis "Lcr" onbekend
B05084|Pootband 08 premium met leer 40 mm|Ankle webbing 08 premium with leather 40 mm|aanname: "pr" = premium
B05445|Webbingband 40 mm|Webbing strap 40 mm|
B05613|Enkelband met schalmgesp 25 mm|Ankle webbing with link buckle 25 mm|
B05840|Pootband voor transponder|Ankle webbing for transponder|
B05847|Enkelband met ovale gesp 40 mm|Ankle webbing with oval buckle 40 mm|
B06078|Enkelband 09 kunststof, geribbeld, bedrukt|Ankle strap 09 plastic, ribbed, printed|
B06848|Enkelband 10 kunststof, geribbeld, onbedrukt|Ankle strap 10 plastic, ribbed, blank|
B06916|Enkelband 05 kunststof met gaten, bedrukt|Ankle strap 05 plastic with holes, printed|
B07001|Pootband 06 met rolgesp en platte D-ring 25 mm|Shackle 06 with roll buckle and flat D-ring 25 mm|
B08611|Aanbindband met haak en klemplaten|Down part with snap and clamping plates|
B09715|Bindband voor runderen, dubbellaags webbing met ring|Binding for cattle, double layer webbing with ring|
B10029|Schuifhalster 02 koe|Slide halter 02 cow|
B10081|Halster kalf met D-ring 40 mm, met 2 rolgespen, versterkt met leer|Halter calf with d-ring 40 mm, with 2x roll buckle|EN-naam uit AKROH_PIM_Master.xlsx
B10085|Halster koe met O-ring, leer, 25 mm|Halter cow with O-ring, leather, 25 mm|
B10088|Halster stier met keelband|Halter bull with throat strap|
B10511|Schuifhalster pink|Slide halter heifer|
B15845|Band 40 mm|Webbing 40 mm|
B15846|Band per meter, 25/27/50/60/62/70 mm|Webbing per metre, 25/27/50/60/62/70 mm|
B16767|Hondenhalsband 40 mm met aangespoten kunststof gesp (Lely 01)|Dog collar 40 mm with moulded plastic buckle (Lely 01)|
B99032|Pootband 05 met O-ring 50 mm|Ankle webbing 05 with O-ring 50 mm|
B99117|Poothijsband 03|Leg lifting strap 03|
C01001|CRS 1-C kokernummer 48 x 59 mm, cijfer 0, 10 stuks per doos|CRS 1-C number block 48 x 59 mm, number 0, 10 pieces per box|
C01008|Set schuifnummers, assortiment|Set of slide numbers, assorted|klantreferentie 9.1185.0450.5 weggelaten
C01009|Halsbandnummers 0-9, 10 stuks, assortiment|Collar numbers 0-9, 10 pieces, assorted|klantreferentie 911850128.6 weggelaten
C01010|Halsbandnummer 0, 10 stuks|Collar number 0, 10 pieces|
C01011|Halsbandnummer 1, 10 stuks|Collar number 1, 10 pieces|
C01012|Halsbandnummer 2, 10 stuks|Collar number 2, 10 pieces|
C01013|Halsbandnummer 3, 10 stuks|Collar number 3, 10 pieces|
C01014|Halsbandnummer 4, 10 stuks|Collar number 4, 10 pieces|
C01015|Halsbandnummer 5, 10 stuks|Collar number 5, 10 pieces|
C01016|Halsbandnummer 6, 10 stuks|Collar number 6, 10 pieces|
C01017|Halsbandnummer 7, 10 stuks|Collar number 7, 10 pieces|
C01018|Halsbandnummer 8, 10 stuks|Collar number 8, 10 pieces|
C01019|Halsbandnummer 9, 10 stuks|Collar number 9, 10 pieces|
C01021|CRS 1 schuifnummerset 1-70, links en rechts, assortiment|CRS 1 slide number set 1-70, left and right, assorted|
C03051|Nekplaatje bedrukt, per stuk|Neck tag printed, per piece|
C04001|Speen 04 met kruisgat|Teat 04 with cross cut|
C04888|Halsbandgewicht 500 gram, D60|Collar weight 500 grams, D60|
C99541|Selectieplaat 01|Selection plate 01|
D01978|Rubberen afdichtring 01|Rubber seal 01|
D06189|Melkschort 05|Milking apron 05|
D06719|Melkschort 03|Milking apron 03|
F01994|Kalverdekje premium XL|Calf coat premium XL|
F02692|Koedeken premium luxe 100 x 160 cm|Cow blanket premium deluxe 100 x 160 cm|
F04071|Speenemmer 01|Calf feeding bucket 01|
F04147|Speen M01 met rond gat|Teat M01 with round hole|mogelijk dubbel met F04973
F04148|Speen M02 met rond gat|Teat M02 with round hole|mogelijk dubbel met F04974
F04156|Terugslagklep voor speenemmer|Non-return valve for calf feeding bucket|
F04789|Speen M03, honingkleur|Teat M03, honey colour|
F04790|Speen M04, honingkleur|Teat M04, honey colour|
F04973|Speen M01|Teat M01|mogelijk dubbel met F04147
F04974|Speen M02|Teat M02|mogelijk dubbel met F04148
F06102|Anti-drinker|Anti-sucking device|zelfde naam als F06103 (verschil alleen kleur)
F06103|Anti-drinker|Anti-sucking device|zelfde naam als F06102 (verschil alleen kleur)
G01799|Halsband met schalmgesp 30 mm|Collar with link buckle 30 mm|staat in subcategorie G01 Feeding: klopt dat?
G07100|Helmschaal ABS maat 3|Helmet shell ABS size 3|
G07635|Helmschaal mini|Helmet shell mini|
H01001|Steel voor schuiver / schep|Handle for pusher / shovel|
H01009|Kuil- / mestschuiver S|Silage / manure pusher S|
H01011|Kuil- / mestschuiver L|Silage / manure pusher L|
H01014|Kuil- / mestschuiver L, hoekig|Silage / manure pusher L, cornered|
H01039|Mestschraper 01 met glasvezel steel|Slurry scraper 01 with fibreglass stick|
H01631|Sneeuw- en graanschep 360 mm met houten steel|Snow and grain shovel 360 mm with wooden handle|
H01676|Kuil- / mestschuiver|Silage / manure pusher|
H01677|Steel voor kuil- / mestschuiver|Stick for silage / manure pusher|
H01698|Mestschraper 01 met aluminium steel|Slurry scraper 01 with aluminium stick|
H01749|Mestschraper driehoekig, kunststof, met schroefdraad|Manure scraper triangular, plastic, threaded|
H01750|Mestschraper MS35|Manure scraper MS35|
H01905|Sneeuw- en graanschep 360 mm met aluminium rand, inclusief steel|Snow and grain shovel 360 mm, aluminium edged, with handle|
H01907|Sneeuw- en graanschep 360 mm, inclusief steel|Snow and grain shovel 360 mm, with handle|
H01908|Sneeuw- en graanschep 480 mm, inclusief steel|Snow and grain shovel 480 mm, with handle|
H02211|Opslagbak 50 liter|Storage bin 50 liter|
H02212|Opslagbak 65 liter|Storage bin 65 liter|
H02213|Opslagbak 75 liter|Storage bin 75 liter|
H02214|Opslagbak 100 liter|Storage bin 100 liter|
H02215|Opslagbak 120 liter|Storage bin 120 liter|
H02216|Deksel voor opslagbak 50/65 liter|Lid for storage bin 50/65 liter|
H02217|Deksel voor opslagbak 75 liter|Lid for storage bin 75 liter|
H02218|Deksel voor opslagbak 100/120 liter|Lid for storage bin 100/120 liter|
H02219|Flexibele emmer 12 liter|Flex bucket 12 liter|
H02220|Flexibele emmer 18 liter|Flex bucket 18 liter|
H02221|Flexibele emmer 25 liter|Flex bucket 25 liter|
H05801|Maatbeker 01, transparant|Dosing cup 01, transparent|
H05802|Maatbeker 02, transparant|Dosing cup 02, transparent|
H05803|Maatbeker 03, transparant|Dosing cup 03, transparent|
H07000|Spanband met ratel, rubber handvat, 50 mm, 5000 kg|Ratchet strap with rubber handle, 50 mm, 5000 kg|
H07005|Spanband met ratel, rubber handvat, 50 mm, 4000 kg|Ratchet strap with rubber handle, 50 mm, 4000 kg|
H07020|Hijsband 1 ton|Lifting sling 1 ton|
H07060|Hijsband 30 mm, 1 ton|Lifting sling 30 mm, 1 ton|TimeLine-naam "C 30 mm 1 ton" onduidelijk
H07065|Rondstrop 60 mm, 2 ton|Round sling 60 mm, 2 ton|
H07080|Rondstrop 150 mm, 5 ton|Round sling 150 mm, 5 ton|
H07149|Nekplaatje 01 onbedrukt, per stuk|Neck tag 01 blank, per piece|staat in subcategorie H07 Ratchets: klopt dat?
H07164|Passant 03, 40 mm|Belt keeper 03, 40 mm|staat in subcategorie H07 Ratchets: klopt dat?
H99991|Weegschaal model 03|Scale model 03|
K01508|Klemplaat 02|Clamping plate 02|
K01515|Gesp 40 x 3,0 mm, verzinkt|Buckle 40 x 3.0 mm, zinc plated|
K01545|Doorngesp 30 mm|Thorn buckle 30 mm|
K01575|Klemplaat 02, set|Clamping plate 02, kit|
K01579|Klemplaat 02 3D, 200 x 55 mm|Clamping plate 02 3D, 200 x 55 mm|
K01592|Ring 01|Ring 01|
K01863|Enkele gesp, gelast, 40 x 4 mm|Simple buckle, welded, 40 x 4 mm|
K03870|D-ring gelast 70 x 10 mm|D-ring welded 70 x 10 mm|
K04968|Snaphaak met ring|Snap hook with ring|
K06948|Gewicht voor D50-gat|Weight for D50 hole|
K06949|Gewicht D60, 60 x 20 mm|Weight D60, 60 x 20 mm|
L01001|Kentekenplaathouder klik voor auto, met reclamerand|License plate holder click for car, commercial|
L01003|Kentekenplaathouder klik 340 x 210 mm, met reclamerand|License plate holder click 340 x 210 mm, commercial|
L01004|Kentekenplaathouder klik 210 x 143 mm, met reclamerand|License plate holder click 210 x 143 mm, commercial|
L02001|Trekhaakdop|Tow bar cap|
L99402|Klem voor kentekenplaathouder, kort, 2 stuks|Clip for license plate holder, short, 2 pieces|
L99403|Klem voor kentekenplaathouder, lang, 2 stuks|Clip for license plate holder, long, 2 pieces|
M01005|Uitvulplaatje 50 x 50 x 7 mm, 96 stuks|Shim 50 x 50 x 7 mm, 96 pieces|
M03902|Beschermhuls 77,5 x 48 mm|Protection sleeve 77.5 x 48 mm|
M99422|Isolator 01|Insulator 01|
M99528|Sluitring 01|Washer 01|
M99533|Schuurblok 01|Sanding block 01|
N01200|Brilglas-kopieerplaatje, 1400 stuks|Lens copy plate, 1400 pieces|
N02001|Toolbox-doos "Thank you"|Toolbox box "Thank you"|
N02002|Bedrukking toolbox, 1 kleur, 1 zijde|Custom print toolbox, 1 color, 1 side|
N02003|Bedrukking kalverdekje premium L-XL, 1 kleur|Custom print calf coat premium L-XL, 1 color|
N02004|Bedrukking kalverdekje standaard, 1 kleur|Custom print calf coat standard, 1 color|
N02005|Bedrukking kentekenplaathouders, 1 kleur|Custom print license plate holders, 1 color|
N02006|Bedrukking melkschorten, 1 kleur|Custom print milking aprons, 1 color|
N02007|Bedrukking trekhaakdop, 1 kleur, 2 zijden|Custom print tow bar cap, 1 color, 2 sides|
N02008|Bedrukking voerbak, 1 kleur, 1 zijde|Custom print feeding bowl, 1 color, 1 side|
N02009|Bedrukking enkelband, 1 kleur|Custom print ankle strap, 1 color|
N02010|Bedrukking planklegger, 2 kleuren|Custom print plank setter, 2 colors|EN-term voor "planklegger" controleren
N02011|Bedrukking voerschep, 1 kleur, 1 zijde|Custom print feed scoop, 1 color, 1 side|
N02012|Bedrukking halsband, 1 kleur|Custom print collar, 1 color|
N02013|Bedrukking emmer 15 liter, 1 kleur, 1 zijde|Custom print bucket 15 liter, 1 color, 1 side|
N02014|Bedrukking emmer 12 liter heavy duty, 1 kleur, 1 zijde|Custom print bucket 12 liter heavy duty, 1 color, 1 side|
N02015|Bedrukking speenemmer, 1 kleur, 1 zijde|Custom print calf feeding bucket, 1 color, 1 side|
N02016|Bedrukking melkemmer 30 liter, 1 kleur, 1 zijde|Custom print milk bucket 30 liter, 1 color, 1 side|
N02017|Bedrukking kalverdekje XS, 1 kleur|Custom print calf coat XS, 1 color|
N02018|Bedrukking kruiwagen, 1 kleur, 2 zijden|Custom print wheelbarrow, 1 color, 2 sides|
N02019|Bedrukking emmer 22 liter, 1 kleur, 2 zijden|Custom print bucket 22 liter, 1 color, 2 sides|
N02020|Bedrukking maatbekers, 2 kleuren, 1 zijde|Custom print dosing cups, 2 colors, 1 side|
N02202|AKROH catalogus 2021|AKROH catalogue 2021|
N02203|AKROH brochure Productontwikkeling & spuitgieten|AKROH brochure Product development & injection moulding|
N02204|AKROH brochure Maatwerk|AKROH brochure Custom made|
N02205|AKROH brochure Automotive|AKROH brochure Automotive|
N02206|Kleurenwaaier standaardkleuren|Color chart standard colors|
N02401|Bedrukking emmer 12 liter, 3 kleuren, 1 zijde|Custom print bucket 12 liter, 3 colors, 1 side|
N02576|Bedrukking, 3 kleuren|Custom print, 3 colors|
N03001|Afstandhouder mondkapje 01|Face mask spacer 01|
N98999|Diversen|Miscellaneous|
"""


def main():
    uitvoeren = '--uitvoeren' in sys.argv
    regels = [r.split('|') for r in NAMEN.strip().splitlines()]
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    now = datetime.now().isoformat(timespec='seconds')
    plan, overgeslagen = [], []
    for code, nl, en, twijfel in regels:
        p = db.execute('SELECT * FROM products WHERE artikelnummer = ?', (code,)).fetchone()
        if p is None or (p['naam_en'] or '').strip():
            overgeslagen.append(code)
            continue
        opm = f'Naam opgeschoond uit TimeLine-naam "{p["naam_nl"]}" - controleren'
        if twijfel.strip():
            opm += f' (LET OP: {twijfel.strip()})'
        plan.append((code, p, nl, en, opm, twijfel.strip()))

    print(f'Op te schonen: {len(plan)}   overgeslagen (al ingevuld of onbekend): {len(overgeslagen)} {overgeslagen}')
    print(f'Met twijfelpunt: {sum(1 for x in plan if x[5])}')
    for code, p, nl, en, _, tw in plan[:8]:
        print(f'  {code}: "{p["naam_nl"]}"\n          NL: {nl}\n          EN: {en}' + (f'\n          ! {tw}' if tw else ''))

    if not uitvoeren:
        print('\nProefrun: niets gewijzigd. Draai met --uitvoeren om door te voeren.')
        return
    pc.backup_db()
    for code, p, nl, en, opm, _ in plan:
        for kolom, label, nieuw in (('naam_nl', 'Naam NL', nl), ('naam_en', 'Naam EN', en),
                                    ('controleren', 'Controleren', opm)):
            db.execute(f'UPDATE products SET "{kolom}" = ?, updated_at = ?, updated_by = ? WHERE artikelnummer = ?',
                       (nieuw, now, GEBRUIKER, code))
            db.execute('INSERT INTO audit (ts, username, action, product_code, field, old_value, new_value) '
                       'VALUES (?,?,?,?,?,?,?)', (now, GEBRUIKER, 'veld gewijzigd', code, label, p[kolom] or '', nieuw))
    db.commit()
    print(f'{len(plan)} producten bijgewerkt.')


if __name__ == '__main__':
    main()
