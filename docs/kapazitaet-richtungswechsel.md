# Richtungswechsel: Ergebnisse und Use Cases

Stand: 31. Dezember 2026

## Kurzfassung

- Der Einbruch beim Wechsel der Betriebsrichtung ist echt: 73 % des üblichen Verkehrs. Er dauert aber nur etwa 10 Minuten.
- Danach liegt der Verkehr etwa 20 Minuten lang bei 108 %. Nach 30 bis 40 Minuten ist der Rückstand im Mittel aufgeholt.
- Je Wechsel fehlen vorübergehend etwa 4 Flüge.
- **Verspätungen:** Landungen in der ersten Viertelstunde fliegen 2,5 Minuten länger an. Über alle Wechsel kommen Flüge danach nicht messbar später an oder weg.
- **Folgerung:** „Kapazität vor dem Wechsel erhöhen“ trägt als eigener Use Case nicht. Der Schaden ist klein, und Flüge lassen sich nur begrenzt früher abfertigen.
- **Neue Richtung:** drei Use Cases aus Sicht der Lufthansa, siehe [Briefings](#use-cases-aus-sicht-der-lufthansa). Dort zählt nicht der kurze Wechsel, sondern welche Richtung den ganzen Tag gilt.

## Frage

Eine Simulation ergab: 100 % Kapazität, beim Wechsel 71 %, danach Aufholen mit 107 %. Stimmt das mit echten Flugbewegungen überein, und lohnt es sich, vorher mehr zu fliegen?

## Messung

48 Wechsel am Tag, April bis Dezember 2026. 100 % ist der übliche Verkehr zur gleichen Uhrzeit am gleichen Wochentag. In eckigen Klammern steht der 90-%-Unsicherheitsbereich.

| Zeit zum Wechsel | Alle (48) | Auf 07 (18) | Auf 25 (30) | Tage ohne Wechsel (192 Zeitpunkte) |
|---|---|---|---|---|
| 60 bis 5 min davor | 100 % [97–103] | 101 % [94–107] | 100 % [96–103] | 101 % [100–102] |
| 5 min davor bis 5 min danach | **73 % [69–77]** | 71 % [65–76] | 75 % [69–81] | 100 % [97–103] |
| 5 bis 25 min danach | **108 % [104–112]** | 103 % [96–110] | 111 % [106–117] | 97 % [95–99] |
| 25 bis 60 min danach | 102 % [97–106] | 99 % [91–105] | 104 % [99–108] | 100 % [98–102] |

- **Landungen trifft es stärker:** 64 % der üblichen Landungen, 82 % der Starts (10 Minuten um den Wechsel).
- **Landepause:** im Median 6,8 Minuten bei Wechseln auf 07 und 5,2 Minuten auf 25, sonst 1,9 Minuten.
- **In Flügen je Stunde:** 58 während des Wechsels, 86 in den 20 Minuten danach, 79 in der Stunde davor.
- **Auf 07 ist das Aufholen nicht gesichert.** 18 Fälle sind dafür zu wenig.
- **Vorher wird nicht mehr geflogen.** In der Stunde davor ist der Verkehr normal.

### Verspätungen einzelner Flüge

46 Wechsel am Tag, davon 16 auf 07 und 30 auf 25. Verglichen wird mit den Flügen 3 Stunden bis 45 Minuten vor dem Wechsel. Vergleichszeitpunkte ohne Wechsel (209) zeigen fast überall weniger als 1 Minute Unterschied.

| | Alle Wechsel | Auf 07 | Auf 25 |
|---|---|---|---|
| Längerer Anflug, erste 15 Minuten | **+2,5 min [2,0 bis 3,0]** | +2,0 [1,5 bis 2,5] | +2,7 [2,2 bis 3,3] |
| Längerer Anflug, 30 bis 60 Minuten danach | +0,1 [−0,2 bis 0,5] | +1,3 [0,6 bis 1,9] | −0,6 [−0,9 bis −0,3] |
| Landung später als üblich, erste 3 Stunden | −0,2 [−1,4 bis 1,0] | +3,1 [1,3 bis 5,2] | −2,0 [−3,3 bis −0,8] |
| Start später als üblich, erste 3 Stunden | −0,4 [−1,6 bis 0,9] | −1,9 [−4,1 bis 0,6] | +0,4 [−1,1 bis 1,9] |

- **Längerer Anflug:** gemessen auf den letzten 150 km und gegen die übliche Zeit der jeweils geltenden Richtung. In der ersten Stunde sind das zusammen etwa 35 Flugminuten je Wechsel.
- **Einzelne Flüge trifft es stärker:** Rund um den Wechsel brauchen 12 % der Landungen mindestens 5 Minuten länger, ohne Wechsel sind es 4 %.
- **Starts:** keine messbare zusätzliche Verspätung.
- **Folgeflug:** Ob das nächste Abheben derselben Flugzeuge später ist, bleibt offen: +1,9 Minuten [−0,4 bis 4,0].
- **Auf 07 und auf 25 heben sich auf.** Bei 07 landen Flüge später, bei 25 früher. Die 16 Wechsel auf 07 sind wenig, und die Ursache ist nicht geklärt.
- „Üblich“ ist die mittlere Uhrzeit derselben Flugnummer an anderen Tagen, nicht der Flugplan.

### Passt die Simulation?

| | Simulation | Gemessen |
|---|---|---|
| Einbruch | 71 % | 73 % |
| Danach | 107 % | 108 % |
| Dauer des Einbruchs | nicht bekannt | etwa 10 Minuten |

Tiefe und Aufholen passen. Ein Einbruch von 30 Minuten auf 71 % passt nicht: Eine solche halbe Stunde gab es bei 12 % der Wechsel und genauso oft an Tagen ohne Wechsel. Die 30 Minuten waren eine Annahme aus dem ersten Entwurf im Canvas, kein Ergebnis der Simulation.

## Durchgerechnetes Beispiel

Flugplan vom Sonntag, 3. Januar 2027 (1.001 Flüge, ohne Fracht). Angenommen: 104 Flüge je Stunde als normale Kapazität, 10 Minuten lang 56 % davon (58 je Stunde), Abflüge höchstens 15 Minuten vor Plan.

| Wechsel | Zusätzliche Verspätung | Mit 60 Minuten Vorziehen |
|---|---|---|
| Um 07:45 UTC, ungünstigster Zeitpunkt | 135 min | 10 min |
| Mittel über alle Zeitpunkte von 06:00 bis 18:45 UTC | 21 min | 1 min |

Das sind Minuten für alle Flüge zusammen. Sie sind gerechnet, nicht gemessen.

## Was das für den Use Case heißt

**Gegen „Kapazität vorher erhöhen“ spricht:**
- Der Schaden ist im Mittel klein und nach 30 bis 40 Minuten vorbei.
- Zum Aufholen reichte die normale Kapazität.
- Ein Abflug vor Plan setzt voraus, dass Passagiere, Gepäck, Crew und Streckenfreigabe früher bereit sind. Einzelne Flüge schaffen das: 17 % der Starts lagen mindestens 10 Minuten vor ihrer üblichen Zeit (252 Tage, geschätzt aus derselben Flugnummer an anderen Tagen). Gezielt für viele Flüge zugleich ist es nicht belegt. Um 07:45 UTC wären es 20 Abflüge auf einmal.
- Landungen lassen sich ebenfalls kaum vorziehen, die Flugzeuge sind schon unterwegs.
- Die genaue Uhrzeit eines Wechsels ist schwer vorherzusagen. Die angezeigte Spanne ist im Mittel 7 Stunden breit.
- Über die Richtung entscheidet die DFS. Planungssysteme für den Bodenverkehr gibt es am Flughafen schon.

**Was übrig bleibt:** die Vorhersage des Wechsels als Information, mit der erwarteten Wirkung (etwa 10 Minuten, etwa 4 Flüge). Ob das jemand im Betrieb braucht, ist noch offen.

**Den Wechsel besser legen:** Auch das ist simuliert, siehe [Simulation Wechselzeitpunkt](simulation-wechselzeitpunkt.md). Eine realistische Regel spart beim Wechsel zurück auf 25 im Mittel 20 Minuten Verspätung für alle Flüge zusammen, im Median nur 7. Das trägt keinen eigenen Use Case.

**Anderes Wetter, gleiche Methode:** Bei starkem Regen (ab 5 mm/h, 11 Tage) lag der Verkehr bei 80 % des Üblichen, bei Nebel unter 550 m bei 92 % (5 Tage). Frost, tiefe Wolken und mäßiger Wind kosteten kaum Verkehr. Für Schnee sind 4 Tage zu wenig, Januar und Februar fehlen.

## Use Cases aus Sicht der Lufthansa

Alle drei beantworten dieselbe Frage: Was weiß Lufthansa schon vor dem Abflug über Frankfurt? Es sind Vorschläge, noch nichts davon ist gebaut.

**Gemeinsame Grundlage: die Anflugzeit hängt von der Richtung ab.** Gemessen sind die letzten 150 km bis zur Landung.

| Anflug aus | Bei Richtung 25 | Bei Richtung 07 | Unterschied |
|---|---|---|---|
| Nordost und Ost | 20 min | 26 min | +6 min |
| Ostsüdost | 21 min | 26 min | +5 min |
| Süden | 24 min | 24 min | unter 1 min |
| Westen | 24 min | 19 min | −5 bis −6 min |
| Nordnordwest | 22 min | 21 min | −1 min |

- **Lufthansa:** Bei 07 sind 52 % der Landungen mindestens 4 Minuten länger im Anflug und 16 % mindestens 4 Minuten kürzer. Im Mittel sind es 2,0 Minuten mehr.
- **Was das Wissen bringt:** Ist die Richtung bekannt, sinkt der mittlere Fehler der Anflugzeit von 2,8 auf 1,9 Minuten. Mehr als 5 Minuten daneben liegen dann 4 % statt 12 % der Landungen. Gerechnet ist mit der tatsächlichen Richtung. Mit einer Vorhersage ist der Gewinn etwas kleiner.
- **Vorhersage der Richtung:** bis 72 Stunden voraus in 93 bis 94 % der Stunden richtig, siehe [Ausblick](direction-outlook.md). An Tagen mit einem Wechsel ist sie unsicherer.

### Briefing 1: Ankunft auf der Langstrecke

> „Ankunft 11:40 Uhr: Richtung 07 zu 90 %. Anflug etwa 6 Minuten länger als bei 25.“ *(erfundenes Beispiel)*

| | |
|---|---|
| **Problem** | Langstrecken werden 10 Stunden und mehr vor der Ankunft betankt. Ist die Landerichtung offen, nimmt man eher zu viel mit oder wird vom längeren Anflug überrascht. |
| **Nutzer** | Flugplanung und Cockpit, bei der Vorbereitung vor dem Abflug |
| **Was sie sehen** | Richtung zur Ankunftszeit mit Wahrscheinlichkeit, Anflugzeit für ihre Anflugseite, Hinweis auf einen möglichen Wechsel |
| **Entscheidung** | Extra-Treibstoff gezielter wählen: weniger bei klarer Lage, bewusst mehr bei unsicherer. Die vorgeschriebene Reserve bleibt unberührt, das Cockpit entscheidet. |

**Wo das Geld steckt:** Rund 4 % des zusätzlichen Treibstoffs werden je Flugstunde allein für das Mittragen verbrannt [1].

| 500 kg weniger Extra-Treibstoff | Gespart |
|---|---|
| Flug von 10 Stunden | grob 200 kg |
| Flug von 1 Stunde | grob 20 kg |

Bei angenommenen 0,80 € je kg sind das etwa 160 € und 16 € je Flug. Die 500 kg und der Preis sind Rechenannahmen, keine Lufthansa-Zahlen.

- **Vorhanden:** Richtungsvorhersage für 4 Tage, Anflugzeiten je Seite.
- **Fehlt:** übliche Extra-Mengen für Frankfurt, der Anteil wegen der Landerichtung, eine Trennung nach Langstrecke.
- **Risiko:** Die Planungssoftware berücksichtigt die Landerichtung vielleicht schon.
- **Test:** An vergangenen Langstreckenflügen prüfen, ob unsere Vorhersage vom Abflugzeitpunkt die Anflugzeit besser trifft als die heutige Planung.

### Briefing 2: Ankunftszeiten für Anschlüsse und Boden

> „Ab 14 Uhr voraussichtlich 07. Flüge aus Osten kommen etwa 6 Minuten später, aus Westen etwa 5 früher. 4 Anschlüsse werden knapp.“ *(erfundenes Beispiel)*

| | |
|---|---|
| **Problem** | Dreht die Richtung, verschieben sich Ankünfte je nach Anflugseite in entgegengesetzte Richtungen. Ein pauschaler Aufschlag passt für keine Seite. |
| **Nutzer** | Leitstelle, Anschlussteam, Planung von Bodenpersonal und Positionen |
| **Was sie sehen** | Eine Liste nur der Flüge, bei denen sich etwas ändert, mit neuer Ankunftszeit und knappen Anschlüssen |
| **Entscheidung** | Anschlussflug kurz warten lassen, Umsteiger früh umbuchen oder begleiten, Personal und Position anpassen |

**Wo das Geld steckt:** weniger verpasste Anschlüsse und weniger Leerlauf am Boden. Eine Verspätungsminute durch Verkehrsflussregelung kostet im europäischen Mittel rund 100 € [2]. Sparen lässt sich nur der Teil, den frühes Wissen wirklich vermeidet, nicht die längere Anflugzeit selbst.

- **Vorhanden:** Richtungsvorhersage, Anflugzeiten je Seite, Live-Positionen, öffentlicher Flugplan.
- **Fehlt:** Umsteiger je Flug, Mindestumsteigezeiten, geplante Positionen. Diese Daten hat nur Lufthansa.
- **Risiko:** Ist der Flug schon in der Nähe, kennt das heutige System die Ankunftszeit selbst. Unser Vorteil liegt in den Stunden davor.
- **Test:** An vergangenen Tagen vergleichen, wie gut Ankunftszeiten 2, 4 und 6 Stunden vorher mit und ohne Richtungsvorhersage stimmen.

### Briefing 3: Start in Frankfurt

> „Abflug 15:20 Uhr: Richtung 25 zu 85 %, Wind 240° mit 12 kt. Wechsel vorher unwahrscheinlich.“ *(erfundenes Beispiel)*

| | |
|---|---|
| **Problem** | Startbahn und Wind bestimmen Startberechnung und Abflugroute. Ändern sie sich kurz vor dem Start, muss das Cockpit neu rechnen. |
| **Nutzer** | Cockpit und Flugplanung, etwa 1 bis 6 Stunden vor dem Abflug |
| **Was sie sehen** | Richtung und Wind zur Startzeit, Anteil der Starts je Bahn, Warnung bei möglichem Wechsel |
| **Entscheidung** | Die wahrscheinliche Bahn und eine Ausweichbahn vorbereiten, die Wahl der Startleistung früher absichern |

**Was wir gemessen haben:** Bei Richtung 25 starten 62 % der Lufthansa-Flüge auf der 18, bei 07 sind es 49 %. Die Richtung verändert also auch die Startbahn. Beim Rollen fanden wir kaum Unterschiede, messbar war aber nur etwa ein Drittel der Starts.

**Wo das Geld steckt:** eher in weniger Aufwand und weniger Verzögerungen kurz vor dem Start als im Treibstoff. Einen Betrag können wir nicht belegen.

- **Vorhanden:** Richtungs- und Windvorhersage bis 24 Stunden und länger.
- **Fehlt:** die Bahn für den einzelnen Flug. Sie hängt auch von Abflugroute und Lotsen ab.
- **Risiko:** kleinster Geldwert der drei. Startdaten aus unserer App dürfen keine zugelassene Berechnung ersetzen.
- **Test:** Piloten fragen, wie oft sie wegen Bahn oder Wind neu rechnen und wie lange das dauert.

### Vergleich und Reihenfolge

| | Geldwert | Eigene Daten reichen | Neu für Lufthansa |
|---|---|---|---|
| **1. Langstrecke** | am besten rechenbar | für einen Test ja | unklar |
| **2. Anschlüsse** | vermutlich am größten | nein, Umsteigerdaten nötig | unklar |
| **3. Start** | klein | teilweise | unklar |

**Vorschlag:** mit 1 beginnen und 2 als Ausbau planen. 3 passt als Zusatz in dieselbe Ansicht. Die Einordnung ist unsere Einschätzung, keine Messung.

### Fragen an Lufthansa

1. Mit welcher Landerichtung und Anflugzeit wird heute geplant?
2. Wie viel Extra-Treibstoff nehmen Flüge nach Frankfurt mit, und wie oft wegen Wind oder Landerichtung?
3. Wann vor dem Abflug steht die Treibstoffmenge fest?
4. Wie viele Anschlüsse gehen verloren, weil Flüge 5 bis 10 Minuten später landen?
5. Wie oft muss das Cockpit wegen einer anderen Bahn neu rechnen?

### Was es schon gibt

- **Lido** plant Routen unter anderem mit Wetterdaten [3]. Ob die Landerichtung in Frankfurt vorhergesagt wird, ist offen.
- **OPSD** hilft, den Flugplan nach Störungen neu zu ordnen [4].
- **Zürich:** Lufthansa und Google haben dort den Bise-Wind vorhergesagt, weil er die Kapazität senkt [5]. Für Frankfurt haben wir nichts Vergleichbares gefunden.

### Grundlage der Zahlen

- 252 Tage vom 1. April bis 23. Dezember 2026, ohne Streik-, Feier- und zwei Unwettertage.
- Nur Flüge mit mindestens 3 Stunden Abstand zu einem Wechsel. Lufthansa heißt: Funkrufname DLH, etwa 295 Landungen am Tag.
- „Anflug aus“ ist die Seite, von der das Flugzeug bei 150 km kommt, nicht das Startland.
- Die Fehlerwerte sind an Tagen geprüft, die nicht in die Anflugzeiten eingingen. „Unbekannt“ heißt: Mittelwert aus beiden Richtungen.
- Jahreszeit und Verkehrsmenge sind nicht getrennt.

## Methode

- **Quelle:** Flugspuren von adsb.lol (ODbL), 262 Tage vom 1. April bis Dezember 2026. Starts und Landungen auf den Parallelbahnen und Starts auf der 18.
- **Abgleich:** Im November 1.088,0 Flüge am Tag gezählt. Fraport meldet 32.652 im Monat, also 1.088,4 am Tag.
- **Wechsel:** aus den benutzten Bahnen erkannt, nicht aus einem offiziellen Status. Zeitpunkt ist die Mitte zwischen der letzten Bewegung in der alten und der ersten in der neuen Richtung auf den Parallelbahnen.
- **Auswahl:** 123 Wechsel, davon 98 am Tag. Ausgewertet sind 48. Weggelassen sind Zeiten vor 7 und nach 20 Uhr Ortszeit, Wechsel mit einem zweiten innerhalb von 3,5 Stunden und Fälle mit weniger als vier Vergleichstagen.
- **Vergleich:** gleicher Wochentag, gleiche Uhrzeit, bis zu fünf Wochen davor und danach, ohne Wechsel in der Nähe.
- **Prüfungen:** April bis August und September bis Dezember ergeben jeweils 73 %. Mit der ersten Bewegung in der neuen Richtung als Zeitpunkt ist der Einbruch flacher (83 % über 15 Minuten), die Zahl der fehlenden Flüge bleibt ähnlich.

## Grenzen

- Gemessen ist der geflogene Verkehr, nicht die mögliche Kapazität.
- Verspätungen sind gegen die übliche Uhrzeit gemessen, nicht gegen den Flugplan. Für 13 % der Flüge gibt es keine verlässliche übliche Uhrzeit.
- Die 104 Flüge je Stunde nannte Fraport im Sommer 2023. Ein neuerer Wert ist nicht gefunden. Gemessen wurden mehr als 100 nur in etwa 1 von 100 Stunden.
- Der Wechsel kann mit Wetter zusammenfallen, das selbst Verkehr kostet. Das ist nicht getrennt.

## Quellen

- Flugbewegungen: https://github.com/adsblol/globe_history_2026
- Verkehrszahlen November 2026: https://www.ajot.com/news/fraport-traffic-figures-november-2026-passenger-traffic-in-frankfurt-affected-by-reduced-flight-capacity
- 104 Flüge je Stunde: https://www.fraport.com/en/business-areas/operations/operations-summer-2023.html
- Flugplan: https://www.frankfurt-airport.com
- Zum Ansehen und Durchspielen: Canvas, Seite „Ops-Konsole“, „Kapazität · Richtungswechsel“
- [1] Mittragen von Treibstoff: https://www.eurocontrol.int/sites/default/files/publication/files/european-airline-delay-cost-reference-values-final-report-4-1.pdf
- [2] Kosten einer Verspätungsminute: https://ansperformance.eu/economics/cba/standard-inputs/latest/chapters/cost_of_delay.html
- [3] Lido: https://www.lhsystems.com/solutions/operations-control-center/lido-flight-4d
- [4] OPSD: https://pubsonline.informs.org/doi/10.1287/inte.2025.0296
- [5] Zürich: https://cloud.google.com/blog/products/ai-machine-learning/how-lufthansa-reduce-flight-delays-with-google-cloud-ml
- Die Quellen [1] bis [5] kennen wir nur aus Suchauszügen, nicht im Volltext.
