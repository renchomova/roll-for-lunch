# Obedy Košice 🍽️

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
  - vlastné weby — `kaviarenslavia.sk` (Slávia), `podlipou.sk` (Pod Lipou), `pivarenbluebell.sk` (Piváreň BlueBell – ChoiceQR „Obedové menu“, Po–Pi 11:00–14:00), `wolt.com` (Blue Bell Bistro – kategória „Týždenné menu“)
  - [menu.pravda.sk](https://menu.pravda.sk/denne-menu/kosice) (zrkadlo Menučka) — Halmi dvor, Hokejka Pub I, U Katky, U Kulinára
  - Scraper zvláda viac ako 10 šablón (parser chain v `scraper.py`) a záznamy tej istej reštaurácie z rôznych zdrojov zlučuje.
- **Top výber:** v `scraper.py` v množine `TOP_IDS` je ručne vybraný zoznam
  kvalitných miest (Blue Bell, Piváreň BlueBell, Pizza Café Napoli, Kozlovňa,
  Slávia, Rosto, Vicolo, Platz, Bistro Váš, IKARUS, Frank, Pod Lipou, ReštiKE,
  Staničná piváreň…). Uprav ho podľa chuti – ID je `mo:<slug>` alebo
  `menucia:<slug>`.
- **Náhodný výber:** tlačidlo 🎲 vyberie náhodnú reštauráciu z tých, ktoré majú
  na zvolený deň menu (rešpektuje filter Top výber / Všetky).
- **Dni:** appka zobrazí všetky dni, pre ktoré existuje menu; predvolí dnešný
  deň, inak najbližší s menu.

## Funkcie appky

- dni s menu (chips) – odo dneška ďalej (staršie dni sa nezobrazujú); predvolený deň je vždy dnešok
- **Top výber** / **Všetky** / **♥ Obľúbené** – obľúbené sa ukladajú do `localStorage`
- filter **ceny** (do 8 / 10 / 12 €) – podľa najlacnejšieho hlavného jedla dňa
- **Týždenné menu** – reštaurácie, ktoré majú len týždennú ponuku (Platz, Villa Regia, Staničná piváreň), ju zobrazujú celý pracovný týždeň a na karte majú zelený štítok „Týždenné menu"
- 🎲 **Náhodne vyber** – vyberie z aktuálne filtrovaného zoznamu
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
