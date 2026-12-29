# Erkenntnisse zur lokalen API (EASYTRON Connect EZE)

Stand: 24.12.2026, Firmware 2.2.39533, angemeldet als Fachmann (Expert).
Ohne Seriennummern, Geräte-IDs, Adressen und Raumnamen der Testanlage.

## System

- Umgelabelte heatapp!-Zentrale. Weboberfläche und API auf Port 80 und 8080.
- Funk: Z-Wave auf 868,42 MHz (laut Handbuch), kein Zigbee.
- **Port 8083 (Z-Way) antwortet ohne Anmeldung.** Jedes Gerät im Heimnetz kann dort
  Befehle ausführen. Nicht ins Internet freigeben, möglichst per Firewall abschotten.

## Am Gerät bestätigt

| Endpunkt | Parameter | Ergebnis |
|---|---|---|
| `/api/room/list` | keine | Räume mit Soll, Tag, Nacht, Min, Max, `roomstatus` |
| `/api/room/switchingtimes/get` | `roomid` | 21 Plätze: 7 Tage zu je 3 Zeitfenstern, leere sind `null` |
| `/shared-gw/api/gateway/dbmodules` | keine | Geräte mit Batterie, Ist, Soll, `lastResponse` |
| `/api/systemstate` | keine | Fehlermeldungen im Klartext |
| `/api/version` | keine, **ohne Anmeldung** | Firmware und Seriennummer. Die Integration erkennt daran die Zentrale |
| `/api/ping` | keine, **ohne Anmeldung** | `uniqueid` ist nur ein kurzer Code und vermutlich nicht eindeutig |
| `/api/room/settemperature` | `roomid`, `temperature` | Solltemperatur des Raums ändert sich sofort |
| `/api/room/settemperature` | zusätzlich `change_mode` = 1 | Nachttemperatur ändert sich, `minTemperature` zieht mit |
| `/api/room/settemperature` | zusätzlich `change_mode` = 2 | Tagtemperatur ändert sich, im Tagbetrieb auch der Sollwert |
| `/api/room/switchingtimes/get2` | `roomid`, `roomname` | wie `get`, Zeiten als `"06:00"` |
| `/api/scene/status` | keine | Szenen Party, Boost, Holiday, Shower, Leave, Standby, Towel |
| `/api/scene/set` | `scene=Standby`, `active=True`, `duration=1`, `rooms=[10]` | nur dieser Raum geht auf 132, Soll und Min auf 16 °C |
| `/api/scene/set` | `scene=Standby`, `active=False`, `duration=0` | Standby endet, Raum wieder wie vorher (121) |
| `/api/scene/getrooms` | `scene` | Räume einer Szene (getestet mit `12`, die App sendet den Namen) |

## Beobachtungen

- `roomstatus` 121: Raum folgt dem Zeitplan (Tag). 131: manuell verstellt.
  Wird der Sollwert wieder auf den Tagwert gesetzt, springt der Status auf 121 zurück.
- `roomstatus` 122 trat bei Räumen auf, deren Sollwert der Nachttemperatur entsprach.
  99 trat zusammen mit `status: "problem"` auf.
- `minTemperature` ist kein eigener Wert, sondern folgt `desiredTempNight`.
  Der Einstellbereich für Tag und Nacht steht in `scheduleTempMin` / `scheduleTempMax`.
- `actualTemperature` fehlt, wenn das Thermostat keinen Kontakt hat.
  `currentTemperature` und `battery` sind dann `"unknown"`.
- `isFailed` bleibt `false`, auch wenn sich ein Gerät seit Wochen nicht gemeldet hat.
  Für die Erreichbarkeit deshalb `lastResponse` auswerten.
- Thermostate wachen alle 300 Sekunden auf und holen sich erst dann neue Sollwerte.
  Gemessen: Raum sofort geändert, Thermostat rund 5 Minuten später.
  `desiredTemperature` in `dbmodules` zeigt den vom Gerät übernommenen Wert.
- `lastResponse` ist in Millisekunden angegeben.
- Schaltzeiten vom Typ `H` sind Tag-Zeiten, außerhalb gilt die Nachttemperatur.
- Der Z-Wave-Betriebszustand (heizt / heizt nicht) wird von den Thermostaten nicht
  unterstützt, eine Ventilstellung ist nicht vorhanden.

## Heizkurve der Wärmepumpe (gemessen, Regler WPMsystem)

- Der Vorlauf-Sollwert ist zwischen 5 und 10 °C außen eine Gerade: bei Steigung 0,6
  und Komfort-Temperatur 22,5 °C sind es 35,9 °C bei 0 °C außen und 0,525 °C weniger
  je Grad wärmer (232 Stundenwerte, mittlere Abweichung 0,02 °C).
- 1 °C mehr Komfort-Temperatur hebt den Vorlauf um rund 1,55 °C. Das passt zu
  1 + Steilheit, die Kurve verschiebt sich also nach rechts und nach oben.
- Unter etwa 0 °C wird die Kurve etwas flacher.
- Die eingestellte Minimaltemperatur begrenzt den Sollwert nach unten.
- Die Wärmepumpe taktet um den Sollwert herum, mit Spitzen bis etwa 6 °C darüber. Im
  Mittel trifft sie ihn.
- Rat aus der Anleitung des Herstellers: Ist es nur in der Übergangszeit zu kühl, den
  Raum-Sollwert erhöhen und die Steigung verringern (Beispiel: 1,0 → 0,83 und
  20 → 23,2 °C).

## ISG (Wärmepumpe)

- Modbus TCP, Regler-Typ 449 (WPMsystem). Liefert Außentemperatur, Heizkreis, Puffer,
  Warmwasser und Betriebsstatus.
- Für die Raumthermostate nicht nötig. Als eigene Integration daneben einrichten:
  `pail23/stiebel_eltron_isg_component`.

## Schaltzeiten

Je Raum 21 Einträge: 7 Wochentage ab Montag mit je 3 Phasen, leere sind `null`. Eine
Phase ist immer eine Zeit mit Tagtemperatur, dazwischen gilt die Nachttemperatur.
Typ `H` ist die normale Tagtemperatur, `L` die zweite (`desiredTempDay2`, in der App
„Comfort Lo“). An der Testanlage gibt es nur `H`.

- `/api/room/switchingtimes/get2` mit `roomid`, `roomname`: Zeiten als `"06:00"`,
  Tagesende als `"24:00"`. Am Gerät geprüft.
- `/api/room/switchingtimes/set2` mit `roomid`, `roomname`, `from`, `to`, `type`: je
  21 Werte durch Komma getrennt, leere Phase = leerer Text. Nutzt die App, und zwar
  mit `from` als `06:00`, `to` als `9:00` bzw. `24:00` und in 10-Minuten-Schritten.
  Am Gerät geprüft: minutengenau, drei Phasen und ein leerer Tag werden gespeichert.
- `roomname` ist `originalName` aus `/api/room/list`, nicht der angezeigte Name. Beide
  unterscheiden sich, sobald ein Raum umbenannt wurde.
- `/api/room/switchingtimes/get` und `set` arbeiten mit Dezimalstunden. `set` nimmt
  alle Phasen als `6-14|…` und funktioniert am Gerät, speichert aber nur eine
  Nachkommastelle: aus 23:20 wird 23:18. Deshalb nutzt die Integration `get2`/`set2`.
- Laut Hilfe der App bleibt eine Änderung von Hand dauerhaft, wenn die Tagphase von
  0 bis 24 Uhr geht.

## Im Code der Weboberfläche gefunden, nicht abschließend getestet

- `/shared-gw/api/gateway/settemperature` mit `id`, `temperature`: einzelnes Gerät.
  Kurztest: Der Hub nimmt den Aufruf an, der Raum-Sollwert bleibt unverändert.
  Ob das Thermostat den Wert übernimmt, ist offen (nach 3 Sekunden zurückgestellt).
- `/shared-gw/api/gateway/turnswitch` mit `id`, `value`: Schaltaktor

## In der EASYTRON-App (Android 1.6) gefunden, nicht getestet

- `/api/scene/set` mit mehreren Räumen (`rooms=[1,2]`) und mit anderen Szenen.
  Beim Ausschalten sendet die App keine Räume mit, die Szene endet also vermutlich
  für alle. Die Integration setzt die übrigen Räume deshalb danach neu auf Standby.
- `/api/scene/setrooms` mit `scene`, `rooms`: Räume einer Szene dauerhaft festlegen
- Bedeutung von `roomstatus`: Zustand 1 bis 18, dazu +40 = heizt, +80 = kühlt,
  +120 = weder noch. Zustände: 1 Auto Tag, 2 Auto Nacht, 3 Party, 4 Tag, 5 Nacht,
  6 Boost, 7 Urlaub, 8 Dusche, 9 Handtuch, 10 Abwesend, 11 manuell, 12 Standby,
  13 Kühlen, 14 Auto Tag 2, 15 Blockade, 16 Economic Load, 17 Sommer,
  18 Fenster offen. 99 ist eine Störung.
  An der Testanlage gesehen: 99, 121, 122, 131, 132. Ein „heizt“-Code noch nicht.

## Offen

- Kein Aufruf zum Ändern der Max-Temperatur gefunden.
- Wirkung einer Woche ganz ohne Schaltzeiten (immer Tag oder immer Nacht?)
