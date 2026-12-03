# Vastgoedchecker — zo start je 'm

Deze versie draait op je **eigen pc** en heeft **geen installatie** nodig —
alleen Python. De **kaart** werkt altijd (tegels via een eigen proxy, geen
browser-/CORS-gedoe) en je kunt de **⚙️ API-keys** invoeren.

> **Zelf-updatend:** `START-WINDOWS.bat` haalt bij elke start automatisch de
> nieuwste versie op uit de GitHub-repo `Stokkie481/vastgoedchecker`. Je hoeft
> dus **nooit meer handmatig uit te pakken** — gewoon starten. Ben je offline,
> dan gebruikt 'ie de versie die je al hebt. Je `data/comments.json` blijft
> staan en wordt nooit overschreven.

## Windows
1. Python moet geïnstalleerd zijn (dat heb je al).
2. Dubbelklik **`START-WINDOWS.bat`**.
3. Hij haalt even de nieuwste versie op en je browser opent op
   **http://localhost:8750**. Klaar.

> Geen pakketten om te installeren — de server gebruikt alleen onderdelen die
> standaard in Python zitten. Werkt dus ook op Python 3.15.

## macOS / Linux
```bash
./start.sh         # of:  python3 serve.py 8750
```

## Andere poort nodig?
`py serve.py 8123` (of pas het nummer in `START-WINDOWS.bat` aan). De kaart
volgt automatisch.

## API-keys invoeren (⚙️ rechtsboven)
- **BAG API-key** (`api.bag.kadaster.nl`): nauwkeurige **voordeuren/eenheden**
  per pand. *BAG bevat geen eigenaren.*
- **Eigenaar-API** (BRK/Eigendomsinformatie): optioneel, voor eigenaren.
- Of per pand een **Eigendomsinformatie-PDF inladen** (knop in detailpaneel).
  *(PDF-inlezen werkt als er een PDF-tool/pypdf op je pc staat; anders gebruik
  je de eigenaar-API.)*

Keys blijven **alleen op je eigen pc** (geheugen, niet op schijf, niet in de pagina).

## Wat zit erin
Overzicht · Splitsbare panden (Rotterdam) · Lege bouwvlakken (Weesp e.o. +
Rotterdam) · 🏥 Maatschappelijk (heel Rotterdam).

**🏥 Maatschappelijk (nieuw)** — alle ~2.300 panden met een maatschappelijke
bestemming in heel Rotterdam (IMRO · BAG), met categorie (zorg / onderwijs /
bijeenkomst / sport / …), gebruiksoppervlak, bouwjaar, gebruiksdoel, buurt en
WOZ-indicatie. Filters op categorie, m², WOZ en bouwjaar.

**⭐ Profiel "lijkt op Jacob Loisstraat" (nieuw, bij Splitsbare panden)** — elk
pand krijgt een profielscore (0-100) op de kenmerken die Jacob Loisstraat sterk
maakten: gestapeld (meerdere lagen), ruim oppervlak, al 2-3 eenheden in één
koopobject, ruimte voor méér, vooroorlogs, woonbestemming/niet-streng. Filter op
min. score, ⭐ = sterk profiel. Detail toont de score + redenen.
  - **BAG-eenheden vs kadastrale splitsing:** de tool ziet uit BAG hoeveel
    wooneenheden (adressen) er al in een pand zitten. Of die ook *kadastraal*
    gesplitst zijn (los verkoopbaar) zie je niet uit open data — check dat per
    pand met **Ophalen** (Kadaster).
  - **🔍 groot pand, 1 eenheid:** mogelijk intern al (niet-geregistreerd)
    opgedeeld of juist goed splitsbaar — check voordeuren (Street View) + Kadaster.

**Splitsbare panden** — filters: m², bouwlagen, voordeuren/eenheden, bouwjaar,
monument (*alle / alleen zónder monument / alleen rijksmonument*) en
**min. gemiddelde WOZ in de buurt** (schuif omhoog om dure wijken te kiezen).
Per pand: Google Satelliet/Street View, WOZ per buurt, rijksmonument-vlag,
on-demand Kadaster/BAG.

**Lege bouwvlakken** — nu met een **betrouwbaarheids-check** die vals-positieven
eruit filtert (begraafplaats, boerenerf met gebouw vooraan, al-bebouwde
gebieden). Standaard staat 'ie op *alleen betrouwbaar*; je kunt verruimen naar
*ook twijfelgevallen* of *toon alles*. Twijfelgevallen krijgen een ⚠ met de
reden. Extra filters: alleen bouwbestemming, max. % al bebouwd.

**💬 Opmerking per woning/kavel** — klik een item open en schrijf onderin wat er
niet klopt (bv. "is begraafplaats", "erf al bebouwd"). Wordt lokaal bewaard in
`data/comments.json`; items met een opmerking krijgen een 💬 in de lijst. Zo
kan ik die fouten er een volgende keer uit halen.

> Screening op open data — geen vergunning-/bouwtoets.
> Problemen? Stuur een screenshot van het zwarte venster, dan help ik.
