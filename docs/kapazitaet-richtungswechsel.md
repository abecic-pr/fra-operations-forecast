# Kapazität beim Richtungswechsel: Ergebnisse

Stand: 31. Dezember 2026

## Kurzfassung

- Der Einbruch beim Wechsel der Betriebsrichtung ist echt: 73 % des üblichen Verkehrs. Er dauert aber nur etwa 10 Minuten.
- Danach liegt der Verkehr etwa 20 Minuten lang bei 108 %. Nach 30 bis 40 Minuten ist der Rückstand im Mittel aufgeholt.
- Je Wechsel fehlen vorübergehend etwa 4 Flüge.
- **Folgerung:** „Kapazität vor dem Wechsel erhöhen“ trägt als eigener Use Case nicht. Der Schaden ist klein, und Flüge lassen sich nicht verlässlich früher abfertigen.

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
- Ein Abflug vor Plan setzt voraus, dass Passagiere, Gepäck, Crew und Streckenfreigabe früher bereit sind. Das ist nicht planbar und in unseren Daten nicht belegt. Um 07:45 UTC wären es 20 Abflüge auf einmal.
- Landungen lassen sich ebenfalls kaum vorziehen, die Flugzeuge sind schon unterwegs.
- Die genaue Uhrzeit eines Wechsels ist schwer vorherzusagen. Die angezeigte Spanne ist im Mittel 7 Stunden breit.
- Über die Richtung entscheidet die DFS. Planungssysteme für den Bodenverkehr gibt es am Flughafen schon.

**Was übrig bleibt:** die Vorhersage des Wechsels als Information, mit der erwarteten Wirkung (etwa 10 Minuten, etwa 4 Flüge). Ob das jemand im Betrieb braucht, ist noch offen.

**Noch nicht untersucht:** ob anderes Wetter, etwa schlechte Sicht, Schnee, Gewitter oder starker Wind, deutlich mehr Verkehr kostet. Das ließe sich mit denselben Daten und derselben Methode messen.

## Methode

- **Quelle:** Flugspuren von adsb.lol (ODbL), 262 Tage vom 1. April bis Dezember 2026. Starts und Landungen auf den Parallelbahnen und Starts auf der 18.
- **Abgleich:** Im November 1.088,0 Flüge am Tag gezählt. Fraport meldet 32.652 im Monat, also 1.088,4 am Tag.
- **Wechsel:** aus den benutzten Bahnen erkannt, nicht aus einem offiziellen Status. Zeitpunkt ist die Mitte zwischen der letzten Bewegung in der alten und der ersten in der neuen Richtung auf den Parallelbahnen.
- **Auswahl:** 123 Wechsel, davon 98 am Tag. Ausgewertet sind 48. Weggelassen sind Zeiten vor 7 und nach 20 Uhr Ortszeit, Wechsel mit einem zweiten innerhalb von 3,5 Stunden und Fälle mit weniger als vier Vergleichstagen.
- **Vergleich:** gleicher Wochentag, gleiche Uhrzeit, bis zu fünf Wochen davor und danach, ohne Wechsel in der Nähe.
- **Prüfungen:** April bis August und September bis Dezember ergeben jeweils 73 %. Mit der ersten Bewegung in der neuen Richtung als Zeitpunkt ist der Einbruch flacher (83 % über 15 Minuten), die Zahl der fehlenden Flüge bleibt ähnlich.

## Grenzen

- Gemessen ist der geflogene Verkehr, nicht die mögliche Kapazität.
- Verspätungen einzelner Flüge sind nicht enthalten. Dafür fehlen Soll- und Ist-Zeiten.
- Die 104 Flüge je Stunde nannte Fraport im Sommer 2023. Ein neuerer Wert ist nicht gefunden. Gemessen wurden mehr als 100 nur in etwa 1 von 100 Stunden.
- Der Wechsel kann mit Wetter zusammenfallen, das selbst Verkehr kostet. Das ist nicht getrennt.

## Quellen

- Flugbewegungen: https://github.com/adsblol/globe_history_2026
- Verkehrszahlen November 2026: https://www.ajot.com/news/fraport-traffic-figures-november-2026-passenger-traffic-in-frankfurt-affected-by-reduced-flight-capacity
- 104 Flüge je Stunde: https://www.fraport.com/en/business-areas/operations/operations-summer-2023.html
- Flugplan: https://www.frankfurt-airport.com
- Zum Ansehen und Durchspielen: Canvas, Seite „Ops-Konsole“, „Kapazität · Richtungswechsel“
