# Zurück auf 25 im ruhigsten Moment: Simulation

Stand: 31. Dezember 2026

## Kurzfassung

- Frage: Spart es Verspätung, wenn der Wechsel von 07 zurück auf 25 auf einen verkehrsarmen Moment gelegt wird?
- Ein Wechsel kostet in der Simulation im Mittel 66 Minuten zusätzliche Verspätung [52–80], für alle Flüge zusammen.
- Bis zu 60 Minuten auf einen besseren Moment zu warten, spart davon im Mittel etwa 20 Minuten [8–32]. Beim mittleren Fall (Median) sind es 7 Minuten.
- In 39 % der Fälle wird es durch das Warten schlechter.
- Rückblickend, mit vollem Wissen, wären höchstens etwa 43 Minuten je Wechsel zu holen [32–54].
- „Wechseln, sobald der Wind es erlaubt“ ist schlechter als die echte Praxis: viel mehr Wechsel und viel mehr Verspätung.
- **Folgerung:** Der Effekt ist rechnerisch da, aber klein: rund 13 Stunden in neun Monaten, verteilt auf alle Flüge. Als eigener Use Case trägt er nicht.

Alle Verspätungen sind gerechnet, nicht gemessen.

## Frage

Beim Wechsel der Betriebsrichtung sinkt der Verkehr für etwa 10 Minuten (siehe `kapazitaet-richtungswechsel.md`). Bei schwachem Wind sind oft beide Richtungen möglich. Dann ließe sich der Zeitpunkt wählen.

Die 25 ist wegen des Lärmschutzes die bevorzugte Richtung. Sie wird bis 5 Knoten Rückenwind beibehalten. Über die Richtung entscheidet allein die DFS.

- **Zurück auf 25** ist deshalb der Hauptfall.
- **Von 25 auf 07** steht nur zum Vergleich da. Früher auf 07 zu wechseln widerspricht der Lärmregel.

## Regeln

Vor dem ersten Lauf festgelegt:

- **Fälle:** Wechsel am Tag zwischen 7 und 20 Uhr Ortszeit mit mindestens vier Vergleichstagen.
- **Kapazität:** 104 Flüge je Stunde. Beim Wechsel 10 Minuten lang 58 je Stunde, wie gemessen.
- **Erlaubt:** höchstens 5 Knoten Rückenwind im 30-Minuten-Mittel, durchgehend zwischen dem echten und dem neuen Zeitpunkt.
- **Fenster:** höchstens 60 Minuten vor oder nach dem echten Wechsel.
- **Vernachlässigbar:** weniger als 10 Minuten Ersparnis je Wechsel, für alle Flüge zusammen.
- **Abstimmen** nur mit April bis August. **Prüfen** mit September bis Dezember.

Verglichen werden:

| Regel | Was sie weiß |
|---|---|
| Echter Zeitpunkt | – |
| Rückblickend bester Zeitpunkt | alles, auch das Ergebnis. Das ist eine Obergrenze. |
| Warten | den üblichen Verkehr aus früheren Wochen und den Wind bis 20 Minuten vorher. Sie wartet ab dem echten Zeitpunkt höchstens 60 Minuten. Wird der Rückenwind auf 07 zu stark, wechselt sie sofort. |
| Früheste Möglichkeit | den Wind. Bis zu 60 Minuten vor dem echten Zeitpunkt. |
| Zufall | nichts. Mittel über alle erlaubten Zeitpunkte. |
| Freie Regel | nur Bekanntes. Sie entscheidet an allen Tagen von 6 bis 22 Uhr selbst, ohne den echten Wechsel zu kennen. |

## Methode

- **Verkehr:** echte Starts und Landungen an Vergleichstagen, im Mittel acht je Wechsel. Gleicher Wochentag, gleiche Uhrzeit, bis zu fünf Wochen davor oder danach, ohne Wechsel in der Nähe. Der Wechseltag selbst wird nie benutzt.
- **Warteschlange:** Schritte von 5 Minuten. Wer zuerst dran ist, fliegt zuerst. Starts und Landungen teilen sich die Kapazität.
- **Zusätzliche Verspätung:** Verspätung mit Wechsel minus Verspätung desselben Tages ohne Wechsel.
- **Kein Selbstbezug:** Die Regel „Warten“ wählt nur mit früheren Tagen und wird an anderen Tagen bewertet.
- **Wind:** 10-Minuten-Messwerte des DWD am Flughafen. Vorhersagen sind archivierte ICON-D2-Läufe ab Oktober, erst ab ihrer Veröffentlichung benutzt.
- **Unsicherheit:** In eckigen Klammern steht der 90-%-Bereich aus wiederholtem Ziehen der Fälle.

## Ergebnisse

### Zurück auf 25 (38 Wechsel)

| Regel | Flüge in den 10 Minuten | Zusätzliche Verspätung | Unterschied zu echt | Längste zusätzliche Schlange | Verschoben im Mittel |
|---|---|---|---|---|---|
| Echter Zeitpunkt | 13,3 | 66 min [52–80] | – | 3,8 Flüge | – |
| Rückblickend, wenigste Flüge | 10,8 | 26 min [20–32] | −40 min [−51 bis −29] | 2,0 | 35 min |
| Rückblickend, wenigste Verspätung | 11,0 | 23 min [17–29] | **−43 min [−54 bis −32]** | 2,0 | 31 min |
| Warten auf die wenigsten Flüge | 12,5 | 51 min [40–63] | −15 min [−28 bis −1] | 3,3 | 26 min |
| Warten auf die wenigste Verspätung | 12,3 | 46 min [36–56] | **−20 min [−32 bis −8]** | 3,1 | 28 min |
| Früheste Möglichkeit | 14,0 | 92 min [73–113] | +26 min [4 bis 50] | 4,3 | 58 min |
| Zufall | 13,4 | 72 min [63–82] | +6 min [−3 bis 15] | 4,0 | 30 min |

- **Summe:** Echt sind es 2.500 Minuten für 38 Wechsel. Warten auf die wenigste Verspätung spart 761 Minuten, also knapp 13 Stunden.
- **Verteilung:** Bei 55 % der Wechsel wird es besser, bei 39 % schlechter. Median −7 Minuten. Bei den mittleren 90 % der Fälle reicht die Wirkung von −113 bis +36 Minuten.
- **Wenige Fälle tragen viel:** Ohne die drei größten Gewinne bleiben im Mittel 10 Minuten.
- **Gegenprobe:** Zufällig bis zu 60 Minuten zu warten bringt nichts (+1 min [−10 bis 11]). Der Gewinn kommt also von der Wahl des Moments.
- **Wind:** In rund 4 der 38 Fälle musste die Regel das Warten abbrechen, weil der Wind auf 07 zu stark wurde. In einem Fall war die 25 am gewählten Zeitpunkt nicht mehr erlaubt.

### Früher und später im Jahr

| Zeitraum | Wechsel | Echt | Warten auf die wenigste Verspätung |
|---|---|---|---|
| April bis August (abgestimmt) | 27 | 77 min [60–95] | −21 min [−38 bis −5] |
| September bis Dezember (geprüft) | 11 | 38 min [23–55] | −18 min [−33 bis −4] |

Die Richtung stimmt auch im Prüfzeitraum. Elf Fälle sind aber wenig.

### Andere Annahmen

| Annahme | Echt | Rückblickend bester Zeitpunkt | Warten auf die wenigste Verspätung |
|---|---|---|---|
| Einbruch 5 Minuten | 24 min | −18 | −7 [−13 bis −2] |
| **Einbruch 10 Minuten, 104 je Stunde** | 66 min | −43 | −20 [−32 bis −8] |
| Einbruch 20 Minuten | 206 min | −109 | −61 [−93 bis −29] |
| Einbruch 30 Minuten | 430 min | −192 | −104 [−159 bis −53] |
| 96 Flüge je Stunde | 132 min | −83 | −45 [−71 bis −20] |
| 110 Flüge je Stunde | 54 min | −34 | −16 [−26 bis −6] |
| Höchstens 3 Knoten Rückenwind | 66 min | −34 | −12 [−22 bis −2] |
| Nur bei stabilem Wind | 66 min | −42 | nicht gerechnet |

Die Dauer des Einbruchs zählt am meisten. Gemessen sind etwa 10 Minuten.

### Freie Regel ohne Kenntnis des echten Wechsels

September bis Dezember, 115 Tage, beide Richtungen zusammen:

| Regel | Wechsel | davon nach höchstens 3 Stunden wieder auf 07 | Zusätzliche Verspätung |
|---|---|---|---|
| Echt | 26 | 1 | 1.086 min |
| Wechseln, sobald erlaubt (5 Knoten) | 188 | 52 | 7.191 min |
| Abgestimmt: höchstens 1 Knoten seit 2 Stunden, dann bis zu 60 Minuten warten | 18 | 0 | 875 min |

- Die abgestimmte Regel ist nicht nachweisbar besser als die Praxis: −1,8 Minuten am Tag [−5,5 bis 1,9].
- Von den 211 gesparten Minuten kommen 135 vom Warten auf einen ruhigen Moment, der Rest von anderen und weniger Wechseln.
- **Mit Windvorhersage** (November und Dezember, 54 Tage): „Sobald erlaubt“ braucht 60 statt 108 Wechsel, 13 statt 34 davon kehren schnell um. Echt waren es 10. Die Vorhersage hilft, reicht allein aber nicht.

### Zum Vergleich: von 25 auf 07 (27 Wechsel)

Echt 52 Minuten [41–63]. Rückblickend wären 32 Minuten zu holen [24–39]. Warten bringt nichts Nachweisbares: −4 Minuten [−11 bis 3].

## Prüfungen

- **Gleiches Ergebnis wie das Modell im Canvas:** 32 von 32 Vergleichsläufen mit dem Flugplan vom 3. Januar stimmen genau überein.
- **Kein Flug geht verloren:** geprüft an 500 zufälligen Tagen.
- **Ohne Einbruch kein Effekt:** genau 0 Minuten.
- **Größenordnung:** Gemessen fehlen je Wechsel etwa 4 Flüge für 30 bis 40 Minuten. Die Simulation ergibt eine zusätzliche Schlange von 3,8 Flügen.

## Grenzen

- **Höhenwind, Böen und Pilotenmeldungen fehlen.** Die DFS nutzt sie. Der erlaubte Spielraum ist deshalb vermutlich zu groß gerechnet.
- **Längere Zeit auf 07:** Warten hält die 07 im Mittel 28 Minuten länger in Betrieb. Das läuft der Lärmregel entgegen.
- **Geflogener statt geplanter Verkehr:** Die Vergleichstage sind durch die Kapazität schon geglättet.
- **Der übliche Verkehr ist nur ein Ersatz** für den Flugplan des Tages. Am selben Zeitpunkt schwankt die Verspätung zwischen Vergleichstagen um etwa 39 Minuten.
- **Eine gemeinsame Kapazität:** Einzelne Bahnen, Abstände und Umwege in der Luft fehlen. Der Einbruch ist in jedem Fall gleich tief.
- **Nachträglich ergänzt:** Festgelegt war Warten auf die wenigsten Flüge. Warten auf die wenigste Verspätung kam beim Bau der Simulation dazu, vor dem ersten Ergebnis. Eine Voruntersuchung zu den Flügen in den 10 Minuten war schon bekannt.
- **Echte Wechsel** sind aus den benutzten Bahnen erkannt, nicht aus einem offiziellen Status. Warum die DFS genau dann gewechselt hat, wissen wir nicht.
- Die freie Regel beginnt jeden Tag um 6 Uhr mit der echten Richtung. Nachtwechsel sind nicht bewertet.

## Folgerung

- Den Moment des Wechsels zu wählen hilft in der Simulation. Der Mittelwert liegt über der festgelegten Schwelle von 10 Minuten, der Median darunter.
- Praktisch ist das sehr wenig: etwa 20 Minuten je Wechsel, verteilt auf alle betroffenen Flüge, bei 38 ausgewerteten Wechseln in neun Monaten.
- Als eigener Use Case trägt das nicht. Sinnvoll wäre höchstens ein Hinweis neben der Wechselvorhersage, etwa „in 25 Minuten ist weniger los“.
- Schneller wechseln brächte mehr als besser legen: Bei 5 statt 10 Minuten Einbruch sänke die Verspätung von 66 auf 24 Minuten.

## Quellen

- Flugbewegungen: adsb.lol (ODbL), https://github.com/adsblol/globe_history_2026
- Wind: DWD, Station 01420, https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/
- Windvorhersage: ICON-D2 des DWD über Open-Meteo (CC BY 4.0), https://openmeteo.s3.amazonaws.com/
- Regeln zur Betriebsrichtung: https://www.umwelthaus.org/fluglaerm/anwendungen-service/aktuelle-betriebsrichtung-und-prognose/
- 104 Flüge je Stunde: https://www.fraport.com/en/business-areas/operations/operations-summer-2023.html
- Einbruch beim Wechsel: `docs/kapazitaet-richtungswechsel.md`
