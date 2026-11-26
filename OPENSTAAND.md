# Openstaande punten en bevindingen (PDOK Import)

Dit bestand legt vast wat er nog open staat en wat we hebben gemeten, zodat het later opgepakt kan worden. Bijgewerkt bij versie 0.30.1.

## Wat af is
Kaart en palet, 2D-lagen (BGT, kadaster, bestemmingsplan), teksten, bomen (met zoekvak), 3D-gebouwen (LoD 2.2, met terugvalstappen en zoeken naar de kleinste groep driehoeken),
3D-terrein (meshes, naadsluiting, viaducten als dun dek, vlak terrein), scheidingen (muren, hekken), hoogtekeuze (NAP of vlak op 0 m), timer, instellingen onthouden, melding bij een nieuwe versie,
handleiding (Markdown en Word), meetinstrumenten (terreincontrole, meshkwaliteit, scheidingen).

## Nieuwe wens: stijlen per soort (functie, fysiek voorkomen, plus-fysiek voorkomen)
Idee: een stijltabel (regels met voorwaarden, een naam en een kleur) die zowel de 2D-vulkleur als het 3D-oppervlak bepaalt; de meest specifieke regel wint, zonder regel valt het terug op de kleur van de laag. Het bestand komt naast de instellingen te staan, zodat je kleuren kunt aanpassen zonder opnieuw te bouwen. 3D: per mesh een eigen oppervlak (`PDOK_<naam>`), alleen aangemaakt voor wat in het gebied voorkomt. Eerst toepassen op 2D en het terrein in 3D; scheidingen (op `bgt_type`) later.
Stand: af en bevestigd door de gebruiker: *Soorten meten* (0.17.5), de stijltabel met palet voor 2D en terrein in 3D (0.18.0), gebouwkleuren met platte en hellende daken (0.18.1), oppervlakken in de map PDOK Import en 2D-lagen per soort (0.19.0), en het meegroeien van een oud stijlbestand met de knop *Stijlbestand bijwerken* (0.19.1).
Palet (0.20.0): opnieuw ingedeeld volgens het goedgekeurde voorstel (een canvas met twee borden).
Nog te doen: de scheidingen in 3D op `bgt_type` (muur, hek, kademuur) en zo nodig meer soorten (water, kunstwerken) zodra gebieden daarvoor waarden laten zien. Eventueel: de bovenkant van een stijlbestand een versie laten bijhouden zodat een nieuwe standaardkleur ook bij een eigen bestand kan worden aangeboden.

## Ideeën voor later (nog niet ingepland)
Uit de verkenning van de BGT-collecties bij PDOK (puntobjecten, vegetatie en labels). Eerst een overzicht van wat er is; wat gewenst is, staat hieronder.

1. **Lichtmasten in 3D: gebouwd in 0.21.0** (als Lamp-element, standaard *Lantaarnpaal 04*; wacht op de test van de gebruiker). Eventueel later ook andere palen en masten (`mast`), op dezelfde manier.
2. **Straatnamen als tekst: gebouwd in 0.25.0** (wacht op de test van de gebruiker; de veldnamen en de eenheid van de hoek zijn nog niet aan echte data getoetst). Oorspronkelijke notitie: Collectie `openbareruimtelabel`: labelpunten met de straatnaam en de hoek waaronder het label staat. Eventueel ook huisnummers (`pand_nummeraanduiding`).
3. **Overige bouwwerken in 3D: een eerste versie is gebouwd in 0.22.0** (wacht op de test van de gebruiker). De hoogte is een aanname per soort in de stijltabel; de BGT heeft er geen en de 3D Basisvoorziening kent een overkapping alleen als terreinvlak. Mogelijke verbeteringen: bij een overkapping ook palen of wanden, een echte trap (helling) voor een toegangstrap, en een hoogte uit het AHN.
4. **3D-hagen.** Collecties `vegetatieobject_lijn` en `vegetatieobject_vlak`, soort `haag`: als morph met een aangenomen hoogte.
5a. **Bomen in groenvlakken: gebouwd in 0.24.0** (wacht op de test van de gebruiker). Maten en afstanden zijn aannames die je in het palet kunt aanpassen (standaardwaarden in `groen.py`); mogelijk later per soort een eigen object en een hoogte uit het AHN.
5. **Boomhoogte uit het AHN.** In de BGT hangt aan bomen geen soort, hoogte of kroon; alleen het soort (`boom` of `haag`) en registratiegegevens. Een hoogte zou kunnen worden afgeleid uit het AHN (oppervlakmodel min maaiveld; PDOK biedt het als WCS). Niet uitgeprobeerd.
6. **Technisch: de BGT-API-basis.** PDOK noemt `api.pdok.nl/kadaster/bgt/ogc/v1` nu de canonieke basis; wij gebruiken nog `api.pdok.nl/lv/bgt/ogc/v1`. Dat werkt nu nog; bij een volgende versie omzetten.
7. *Optioneel:* *Soorten meten* uitbreiden met puntobjecten, zodat je per gebied ziet welke soorten palen, putten, borden en meubilair er staan (nu telt het alleen de vlaklagen en de bomen).

Aandachtspunt: bomen, palen en straatmeubilair zijn in de BGT zogenoemde plus-objecten (het BGT-type staat in de voorbeelden op *niet-bgt* en de soort in `plus_type`); ze worden door gemeenten niet overal bijgehouden. In sommige gebieden ontbreken ze dus in de bron.

## Nog open (stand 25 november 2026)
Verbeteringen aan wat er is:
1. **Survey Point en model dicht bij het nulpunt.** Het model staat nu op RD-coordinaten (ver van het projectnulpunt); Archicad kan daar beeldproblemen door geven. Oplossing: de bestaande Survey Point-omrekening (`PROJECTLOCATIE_GEBRUIKEN`, nu uit) inschakelen en combineren met de nulpuntcorrectie. Moet eerst in Archicad worden getest, met een project waarin het Survey Point is ingevuld; de eerdere test gaf niet wat de bedoeling was.
2. **Echte sprongen in het terrein:** zijwanden of een talud van 0,3 tot 1 m tussen twee vlakken (bijvoorbeeld de stoep met 0,51 tot 0,58 m verschil bij 260316.7 / 482376.9). Bestaat in de bron; nu alleen zichtbaar als spleet.
3. **Bijwerken van gewijzigde objecten** (nu worden bestaande objecten overgeslagen, niet bijgewerkt); en een ID op oude vlakken (zonder ID worden ze bij de eerste import met 0.29.x nog een keer getekend).
4. **Uitschieters:** 30 cm aanraden als standaard (de test stond op 10 cm, wat veel punten aanpast).
5. **Meshkwaliteit:** de bronranden van steile driehoeken als lijnen meegeven; een hoekpunt van 0,8 m te hoog in PlantCover 01KPTKEVQQB2QZ13DV9GBC3VP1 (zie hieronder); overlap van 83 driehoeken.
6. **Technisch:** BGT-API-basis omzetten naar `api.pdok.nl/kadaster/bgt/ogc/v1`.

In de volgorde die is afgesproken:
1. **Meer Archicad-versies (27, 28, 30):** bouwen voor die versies; alleen 29 is getest.
2. **Viaducten en bruggen:** geparkeerd (dek in meerdere stukken, niet vlak, tot 4 m hoogteverschil).
3. **Mac:** eerst een kleine pilot met een testgebruiker (andere Python, ondertekenen, `127.0.0.1` in het palet).

Nieuwe functies (ideeen):
- 3D-hagen, scheidingen in 3D op `bgt_type`, boomhoogte uit het AHN, andere palen en masten, huisnummers, *Soorten meten* met puntobjecten.

## Bevindingen uit de meshkwaliteit-meting (gebied x 259808 tot 259968, y 482770 tot 482887, na versie 0.17.4)
- **Goed:** 99,3% van het terreinoppervlak ligt binnen 1 cm van de bron, 99,8% binnen 5 cm, 100% binnen 20 cm (gewogen naar oppervlak in plattegrond). Op de hoekpunten is het gemiddelde verschil 0,0 tot 0,3 mm; 2 van 8.673 hoekpunten wijken meer dan 5 cm af (was 10 van 12.666 vooraf).
- **Gaten:** er zijn er nog 1 (0 m2). Eerder leken er 324 (335 m2); dat waren verticale brondriehoeken (kademuurtjes, taluds), die een mesh niet kan weergeven.
- **Afwijkingen hangen af van de helling:** onder 30 graden 0,4% boven 5 cm; 30 tot 60 graden 4,3%; 60 tot 80 graden 6,8%; vanaf 80 graden 11,6%. Oorzaak: dezelfde punten, maar Archicad verdeelt ze anders in driehoeken. Een mogelijke verbetering (nog niet gebouwd): de bronranden van steile driehoeken als lijnen (sublines met twee punten) meegeven. Raakt ongeveer 4,5% van het oppervlak, maakt meshes zwaarder.
- **Nog te onderzoeken:**
  - Een hoekpunt van PlantCover 01KPTKEVQQB2QZ13DV9GBC3VP1 bij (259906.1, 482786.0) ligt 0,8 m te hoog (bron 41,00 m). Dit bleef bestaan na het verlagen van de naaddrempel, dus het zit niet in het gelijktrekken van naden.
  - Overlap: 83 driehoeken (0,4%) liggen dubbel op dezelfde hoogte en dat ontstaat bij het importeren (de bron overlapt daar niet). Betrokken meshes: 01KPMC1C8M07 en 01KPMC1C8FBC; 01KP7PWZKW40 met 01KPHVFAE87J en 01KPMC1CC0WH; 01KPHVEWHT90 met 01KPHVFP1NFM. Een deel van die meshes is waarschijnlijk teruggezet naar de oorspronkelijke omtrek of zonder naadsluiting gemaakt.
  - Archicad maakt ongeveer twee keer zoveel driehoeken als de bron (21.053 tegen 10.718), met 23% scherper dan 5 graden. De hoogte lijdt daar niet onder; wel een eventuele reden om meshes lichter te maken.
- **Scheidingen** in dit gebied: 11 muren, onderkant gemiddeld +1 cm op het terrein in de bron, alle 11 met open randen (alleen zijkanten en bovenkant), geen spleten of hoogteverschillen op de hoeken.

## Naadsluiting
Uitschieters (0.26.0): `terrein.gladstrijken_uitschieters`, standaard 0,30 m, instelbaar in het palet (0 = uit). Gemeten op tegel 260000_482000 (970.000 hoekpunten): bij 0,30 m worden 988 hoekpunten (0,10 %) aangepast (gemiddeld 0,39 m, hoogstens 1,5 m); in 300 x 300 m rond 260250 / 482850 zijn dat er 27. De grote sprongen (37 posities in dat gebied, 0,5 tot 0,9 m, op twee plekken 2,5 en 3,7 m, meestal weg tegen groen) zijn echte discontinuïteiten in de bron en blijven bestaan. Mogelijke vervolgstappen: de spleten dichten met zijwanden, of een talud van 0,3 tot 1 m tussen weg en groen.
De drempel `NAAD_MAX_VERSCHIL` staat op 0,10 m (was 0,75 m; een stap van 50 cm werd daardoor platgetrokken). Instelbaar in het palet; zie README 0.17.4.

Naadsluiting, herstel (0.27.0): in het gebied van het gelogde voorbeeld (x 260204-260411, y 482286-482500, uitschieters 10 cm) werden 23 van 312 meshes teruggezet naar hun oorspronkelijke omtrek, waardoor daar de aansluiting verloren ging. Oorzaak voor de meeste: een buurpunt dat al een hoekpunt van de eigen mesh was (samengevoegd binnen de marge) werd nog eens als tussenpunt in een nabije eigen rand ingevoegd, waardoor de omtrek zichzelf raakte. Dat wordt nu overgeslagen. Daarnaast probeert `herstel_mesh` een ongeldige omtrek lokaal te herstellen (korte randen weg, raakpunten terug naar de oorspronkelijke plek of weg, anders 1 tot 4 cm naar binnen) voordat teruggezet wordt. Resultaat in dat gebied: 13 meshes hersteld, 1 nog teruggezet (aan de gebiedsrand). De echte sprongen in de bron blijven: bij (260316.7, 482376.9) en (260318.8, 482377.1) loopt het verschil tussen twee stoepdelen op van 0,51 naar 0,58 m. Die vragen om zijwanden of een talud (open punt).

## Opgelost: verschoven import en dubbelen (18-19 november 2026, versies 0.27.0 tot 0.29.2, release 0.29.2)
- **Verschoven tweede import:** oorzaak was het virtuele nulpunt van Archicad (`ACAPI_ProjectSetting_GetOffset`): na opslaan en heropenen meet Archicad alle API-coordinaten vanaf een verschoven punt (gemeten: 0, 0 in een leeg project; x 252632,2171, y 469734,0802 na heropenen). De add-on leest die verschuiving (`kaart.lees_virtueel_nulpunt`, C++-opdracht `GetProjectOffset`) en trekt hem van alle coordinaten af. Bevestigd door de gebruiker. Zie ook Graphisoft "Far From Origin Troubleshooting Guide": beeldproblemen vanaf circa 2-3 km van het projectnulpunt (3D-flikkering), Lightworks tot circa 10 km.
- **Naadsluiting (0.27.0):** meshes worden lokaal hersteld in plaats van teruggezet (13 hersteld, 1 teruggezet in het testgebied; voorheen 23 teruggezet).
- **Geen dubbele 2D-elementen (0.29.0 tot 0.29.2):** vlakken op ID (`bgt-<laag>-<id>`), lijnen op geometrie (1 cm, grens op een kwart cm), teksten op plek. Getest: tweede import slaat alles over.

## Test Survey Point (25 november 2026, versie 0.30.1)
Omrekening RD -> project (Survey Point) -> API (min virtueel nulpunt) staat aan; bij Survey Point 0, 0, 0 verandert niets. Testplan: nieuw project; Locatie-instellingen > Survey Point: Easting -259900, Northing -482900, Elevation 0 (project in mm: -259900000 en -482900000, of tijdelijk lengte-eenheid meters; Easting/Northing = min de RD van het projectnulpunt); Project North ongewijzigd (90 graden). Import van x 259893-259979, y 482847-482993: het log moet melden dat het projectnulpunt op RD (259900, 482900) ligt, en de objecten moeten dicht bij het projectnulpunt staan (binnen ongeveer 100 m). Dan opslaan, Archicad herstarten, project openen en dezelfde import nog eens: alles moet worden overgeslagen en niets mag verschuiven. Te controleren: de plek van een pand ten opzichte van de PDOK-kaart, en later Project North en Elevation.
