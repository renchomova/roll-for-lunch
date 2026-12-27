# Roll for Lunch ✦

Brand: **Roll for Lunch** (text, wordmark, App Store názov) · digitálny krátky tvar **Roll4Lunch** (ikona/manifest short_name, domény roll4lunch.com/.sk, handle).
Claim: „Kam dnes na obed?"

Malý web, ktorý na jednom mieste zhromažďuje denné obedové menu kvalitných košických
reštaurácií a umožňuje vybrať si náhodne.

## Štruktúra

```
obedy-kosice/
├── scraper.py        # sťahuje menu z moje-obedy.sk a menucia.sk → data/menus.json + web/data.js
├── data/menus.json   # dáta (reštaurácie → dni → skupiny → jedlá)
└── web/
    ├── index.html
    ├── style.css
    ├── app.js
    └── data.js       # vygenerované scraperom (window.OBEDY = {...})
```

## Spustenie

```bash
cd ~/Projects/obedy-kosice
python3 scraper.py          # stiahne aktuálne menu (obvykle pár sekúnd)
open web/index.html          # otvorí appku v prehliadači
```

Web je statický (žiadny server netreba) – dá sa otvoriť priamo ako súbor, alebo
nahrať na GitHub Pages / Netlify / akýkoľvek statický hosting.

## Ako to funguje

- **Zdroj dát:**
  - [moje-obedy.sk](https://moje-obedy.sk/kosice/) — 24 košických reštaurácií (rôzne šablóny stránok)
  - [menucia.sk](https://menucia.sk) — Pizza Café Napoli, IKARUS, Bistro Mimi
  - vlastné weby — `kaviarenslavia.sk` (Slávia), `podlipou.sk` (Pod Lipou), `pivarenbluebell.sk` (Piváreň BlueBell – ChoiceQR „Obedové menu“, Po–Pi 11:00–14:00), `bakosbistro.sk` (Bakoš Bistro – sekcia „Obedové menu“), `littleindiakosice.sk` (Little India – Denné menu + ceny z Wolt „OBEDOVÉ MENU"), `wolt.com` (Blue Bell Bistro – kategória „Týždenné menu“; The Punjab – kategórie „Kuracie / Vegetarianske / Mix menu <day>")
  - [menu.pravda.sk](https://menu.pravda.sk/denne-menu/kosice) (zrkadlo Menučka) — Halmi dvor, Hokejka Pub I, U Katky, U Kulinára
  - Scraper zvláda viac ako 10 šablón (parser chain v `scraper.py`) a záznamy tej istej reštaurácie z rôznych zdrojov zlučuje.
- **Roll (náhodný výber):** v hero vpravo je **roll panel** (kocka, veľké tlačidlo **„Hoď kockou"** 74 px vysoké, pulzujúci glow, text s počtom možností); na mobile je tlačidlo full-width pod nadpisom a navyše plávajúce okrúhle tlačidlo s kockou vpravo dole (vždy po ruke); klávesnica **R** na desktope. Po kliknutí sa točí kocka, mená sa rýchlo striedajú (~1,1 s), vibrácia na mobile, potom sa ukáže výsledok „Dnes ti padlo…" s počtom možností („Vyberám z N reštaurácií"), tlačidlami **Hoď znova / Zdieľať / Zavrieť** a štatistikou *„Tvoj roll vybral už N× · X dní po sebe si nechal rozhodnúť"* (`localStorage obedy-kosice-rolls`)
- **Ikona a brand:** kocka (logo v hlavičke, `icon.svg`, `apple-touch-icon.png`, PWA ikona); `og.png` (1200×630) pre náhľady pri zdieľaní (OG/Twitter meta v `index.html`)
- **Dni:** zobrazujú sa len dnešok a budúce dni s menu; predvolený je vždy dnešok.
- **Téma:** predvolená je svetlá, tmavú prepneš ikonkou ☀/☾ (uloží sa do `localStorage`).

## Funkcie appky

- **Mestá:** Košice · Prešov · Žilina · Bratislava – prepínač v hlavičke (`?mesto=presov` a pod.; dáta v `web/data-<mesto>.js`)
  - `menu.pravda.sk` (menucka) city stránky obsahujú mix regiónov → filtruje sa podľa adresy mesta (Žilina: Penzión Central Park, Máj, Marína, Lux, Smreková Koliba; Bratislava: Pulitzer, Štefánka, SantaFe…)
  - Prešov navyše vlastný web: Reštaurácia Soraya (`restauraciasoraya.sk`, denné menu podľa dňa `?den=YYYY-MM-DD`) + Andiamo Eperia (týždenné menu) + Brejk bistro z moje-obedy
  - dni (chips) sú vždy **8 dní od dneška** (dá sa preklikávať aj na dni bez menu – stlmené, s hláškou), plus dni s menu za tým; predvolený deň je dnešok (ak nemá menu, najbližší deň s menu)
- **Kam dnes na obed?** – nadpis sa mení podľa dňa: „Kam dnes…", „Kam zajtra…", „Kam v stredu 30. decembra…"; **nezmenšuje sa na 1 riadok** – dlhší dátum sa zalomí na 2 riadky (balancované `text-wrap: balance`, mierne menšie písmo cez triedu `.long`), na mobile 2 riadky; denné menu, `Všetky` (default) / `♥ Obľúbené`; zoznam zoradený od stredu mesta (alebo od zadanej polohy)
- **Poloha (adresa alebo GPS):** input s našeptávačom (Photon, prioritne v meste, aj bez diakritiky) alebo tlačidlo ◎ „Použiť moju polohu" (geolocation – treba povoliť prístup); po zadaní sa vzdialenosti a zoradenie prerátajú odtiaľ (zobrazuje sa len „x,x km"), uloží sa pre každé mesto zvlášť do localStorage; ✕ zruší (späť na vzdialenosť od centra). Zvolené mesto sa tiež pamätá. Pri zadanej polohe sa dá adresa rovno prepísať (select-on-focus), pri nevybratí sa vráti pôvodná.
- **Prázdny stav:** ak mesto nemá menu na dnes/ďalšie dni, ukáže sa „naposledy publikované … · Zobraziť staršie menu" (staršie dni sa inak nezobrazujú)
- **Zdieľať + QR:** tlačidlo v hlavičke → QR kód na aktuálnu URL (lokálne generovaný, `qrcode.min.js`), „Kopírovať odkaz" a natívne `navigator.share` („Zdieľať…"). Navyše **Zdieľať** na každej karte (text „Reštaurácia – adresa, Menu dnes: …") aj v náhodnom výbere („Dnes mi náhodný výber vybral: …"); odkaz je deep link `?r=<id>&d=<iso>`, ktorý po otvorení zvýrazní a odscrolluje na kartu.
- **Web reštaurácie:** ak má `website`, karta aj picker zobrazia pilulku/link „Web ↗"
- **Filtre:** v lište je kompaktný riadok (Obľúbené | Všetky, cena, hľadanie, poloha) a pod ním **inline chipy** typov jedál (Vegetariánske, Šalátové menu, Otvorené v nedeľu) + select alergénov — všetko bez modálu a bez sticky, takže výsledky vidno naživo pri kliknutí a pri scrolle nič neposkakuje; keď je filter aktívny, svieti chip a zobrazí sa „Zrušiť filtre ✕"
- **Obľúbené** sú v prepínači na prvom mieste, `Všetky` je predvolené; obľúbené sa ukladajú do `localStorage`
- **Najlacnejšie** v štatistike a cenové filtre (≤ 8/10/12 €) sa počítajú z hlavných jedál — polievky („Polievky", vývar, kyselica, kapustnica…) sa ignorujú
- **Hľadanie** (líšta) matchuje názov reštaurácie, adresu aj názvy jedál; adresa firmy má našeptávač cez Photon (komoot, CORS, bez kľúča) s fallbackom na Nominatim, oboje bez diakritiky
- **Layout:** masonry stĺpce (JS rozdeľuje karty do flex stĺpcov – vrchy stĺpcov sú presne zarovnané), lišta nie je sticky (pri scrolle nič neposkakuje), animácie len pri prvom načítaní / zmene dňa, responzívne breakpointy 900 / 760 / 640 px
- dni s menu (chips) – odo dneška ďalej (staršie dni sa nezobrazujú); predvolený deň je vždy dnešok
- **Všetky** (default) / **♥ Obľúbené** – obľúbené sa ukladajú do `localStorage`; zoznam je zoradený od centra Košíc
- filter **ceny** (do 8 / 10 / 12 €) – podľa najlacnejšieho hlavného jedla dňa
- **Týždenné menu** – reštaurácie, ktoré majú len týždennú ponuku (Platz, Villa Regia, Staničná piváreň), ju zobrazujú celý pracovný týždeň a na karte majú zelený štítok „Týždenné menu"
- 🎲 **Hoď kockou (roll)** – vyberie z aktuálne filtrovaného zoznamu (R na klávesnici, FAB na mobile)
- odkaz na mapu pri každej reštaurácii
- **otváracie hodiny + telefón na rezerváciu** – hodiny z OpenStreetMap (Overpass, ručne overené párovanie), telefón z moje-obedy JSON-LD / Menučky / OSM; v pickeri aj e-mail a web
- **PWA** – `manifest.webmanifest`, `sw.js` (offline cache), ikona; po nasadení na HTTPS sa dá pridať na plochu telefónu

## Nasadenie online (GitHub Actions + Pages)

Web je čisto statický (bez buildu). Dáta obnovuje **GitHub Actions** (`.github/workflows/refresh.yml`) — v pracovné dni behá `scraper.py`, commitne `data/menus.json` + `web/data.js` a GitHub Pages hneď servírujú novú verziu. Mac nemusí byť zapnutý.

**Prvotné nastavenie (raz):**
1. Prihlás sa do GitHub CLI: `gh auth login` (vyber GitHub.com → HTTPS → Login with a web browser).
2. Spusť `./publish.sh` — vytvorí repo `obedy-kosice`, pushne kód a zapne GitHub Pages (`build_type=workflow`, deploy rieši `.github/workflows/pages.yml` z priečinka `web/`).
3. Stránka bude na `https://<tvoj-username>.github.io/obedy-kosice/` (build trvá ~1 min). Teraz beží na **https://renchomova.github.io/obedy-kosice/**.
4. Na mobile otvor odkaz → **Pridať na plochu** → máš appku (fullscreen, ikona, offline).

Alternatívy: **Netlify Drop** (<https://app.netlify.com/drop>, pretiahni `web/`), **Cloudflare Pages** (direct upload `web/`), lokálne `python3 -m http.server 8123 --directory web`.

Manuálne spustenie obnovy dát: GitHub → Actions → „Obnova menu (Obedy Košice)" → *Run workflow*.

Dáta sa obnovujú lokálne (cron 9:00 a 11:00 pracovné dni) do `web/data.js`; po každej zmene stačí znovu nahrať `web/data.js` (alebo celý `web/`).

## Poznámky

- Stránky sa aktualizujú počas pracovných dní (niekedy až okolo 10.–11. h),
  cez víkend a sviatky môžu menu chýbať.
- Ak chceš pridať reštauráciu, ktorá nie je na moje-obedy/menucia, treba doplniť
  parser jej webu do `scraper.py`.
