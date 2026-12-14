# LoxBerry-Plugin: Weenect GPS Tracker

Bindet Weenect-GPS-Tracker (Katzen, Hunde, Personen) über die Weenect-Cloud in Loxone ein: Werte per MQTT, Befehle per HTTP oder MQTT. Dazu kommt eine Automatik, die beim Annähern an eine Gefahrenzone (z.B. die Straße) das Blinklicht des Trackers einschaltet.

> Inoffizielles Plugin, nicht von Weenect unterstützt. Es nutzt dieselbe Cloud-API wie die Weenect-Web-App (my.weenect.com) und die Home-Assistant-Integration [hass-weenect](https://github.com/eifinger/hass-weenect). Ein Weenect-Abo ist nötig.

## Funktionen

| Bereich | Details |
|---|---|
| Werte → Loxone | Akku %, online, Position, GPS-Genauigkeit, GSM, Trackermodus, Alter der letzten Meldung, Abstand zu Zuhause, Zonen (drin/draußen), Abstand zur Alarmzone |
| Trackermodus | `0` = Eco Plus (GPS aus) · `1` = Smart (1 min) · `5` = Eco (5 min) · `30s` = Active · `10s` = Active Plus |
| Licht | blinkend oder dauerhaft, 1/2/5/10/30 min, `0` = aus |
| Weitere Befehle | Klingeln, Vibrieren, Position anfordern, Super-Live |
| Alarmzone | Blinken beim Annähern an eine Zone bzw. beim Betreten, Nachtriggern, Limit pro Aufenthalt, Licht aus beim Verlassen |
| Zonennähe | in der Nähe der Alarmzone automatisch schnellerer Modus (Active / Active Plus), danach zurück zum vorherigen Modus |

Voraussetzungen: LoxBerry ab 3.0 mit MQTT Gateway. Die Python-Pakete `python3-requests` und `python3-paho-mqtt` werden bei der Installation automatisch mitinstalliert.

## Installation

1. Unter [Releases](../../releases) die ZIP-Datei herunterladen.
2. LoxBerry → Plugin-Verwaltung → ZIP installieren.
3. Auf der Plugin-Seite die Weenect-Zugangsdaten eintragen und speichern. Die Tracker-Tabelle zeigt danach Akku, Modus und Zonen.
4. Bei Problemen hilft der Button „API-Diagnose“.

## Werte in Loxone (MQTT)

Im LoxBerry MQTT Gateway `weenect/#` abonnieren. Pro Tracker gibt es retained Topics unter `weenect/<tracker>/…`, wobei `<tracker>` der Trackername in Kleinbuchstaben ist (z.B. `minka`):

| Topic | Bedeutung |
|---|---|
| `battery` | Akku in % |
| `online` | 1/0 |
| `mode`, `interval_min` | Trackermodus und GPS-Intervall in Minuten (0 = GPS aus) |
| `age_s` | Sekunden seit der letzten Meldung |
| `latitude`, `longitude`, `accuracy_m` | Position und GPS-Genauigkeit |
| `distance_home_m` | Abstand zu Zuhause (Koordinaten in den Einstellungen eintragen) |
| `zone_<name>` | 1 = in dieser Weenect-Zone |
| `alarm_zone` | 1 = in der Alarmzone |
| `alarm_armed` | 1 = Automatik freigegeben |
| `alarm_active` | 1 = Blinkauslöser aktiv (inkl. Vorwarnabstand) |
| `dist_alarm_m` | Abstand zur Alarmzone in Metern |
| `last_command` | Ergebnis des letzten Befehls |

Das MQTT Gateway legt daraus virtuelle Eingänge an, z.B. `weenect_minka_battery`.

## Befehle aus Loxone

**Virtueller Ausgang** mit der Adresse `http://<loxberry>`:

```
/plugins/weenect/cmd.php?t=<tracker>&c=interval&v=<v>     0 / 1 / 5 / 30s / 10s
/plugins/weenect/cmd.php?t=<tracker>&c=alarm&v=<v>        Alarmzonen-Automatik 1 = frei, 0 = gesperrt
/plugins/weenect/cmd.php?t=<tracker>&c=flash&v=5          Blinken 5 min (0 = aus)
/plugins/weenect/cmd.php?t=<tracker>&c=light&v=5          Licht dauerhaft 5 min
/plugins/weenect/cmd.php?t=<tracker>&c=ring               Klingeln
/plugins/weenect/cmd.php?t=<tracker>&c=vibrate            Vibrieren
/plugins/weenect/cmd.php?t=<tracker>&c=refresh            Position anfordern
/plugins/weenect/cmd.php?t=<tracker>&c=superlive          Super-Live
```

Alternativ per **MQTT**: Payload an `weenect/<tracker>/cmd/<befehl>` senden, z.B. `weenect/minka/cmd/interval` mit `5`.

`cmd.php` ist ohne Passwort erreichbar, damit der Miniserver es aufrufen kann. Es nimmt nur die oben genannten Befehle an. Der LoxBerry sollte nicht aus dem Internet erreichbar sein.

## Alarmzone (z.B. Straße)

Die Zonen legst du wie gewohnt in der Weenect-App an. Im Plugin unter „Alarmzone → Blinken“ einstellen:

- **Zonenname:** Name einer Zone, oder `*` für alle Zonen vom Typ „Gefahr“.
- **Blinkdauer je Auslösung** und **max. Blinkzeit pro Aufenthalt** (schont den Akku).
- **Vorwarnung ab Abstand (m):** Das Blinken startet schon vor der Zone. Die GPS-Ungenauigkeit wird abgezogen, mit Hysterese gegen GPS-Zittern.
- **Schneller Modus in Zonennähe:** Ab dem eingestellten Abstand wird Active oder Active Plus gesetzt. Weiter weg kommt der vorherige Modus zurück.
- **Licht aus beim Verlassen.**

Die Lage prüft das Plugin selbst anhand der Zonengeometrie (Polygon oder Kreis).

**Freigabe aus Loxone:** Mit `c=alarm&v=0/1` lässt sich die ganze Automatik (Blinken und schneller Modus) sperren oder freigeben, z.B. nur bei Dunkelheit. Der Zustand bleibt auch über einen Neustart erhalten und wird als `alarm_armed` gemeldet. Beim Sperren geht ein laufendes Alarm-Blinken aus, und der Modus wird zurückgestellt. Wird die Automatik freigegeben, während der Tracker schon in der Zone ist, blinkt es sofort.

**Modus aus Loxone + Zonennähe:** Der zuletzt per `c=interval` gesetzte Modus gilt als Grundmodus. Nach der Zonennähe kehrt das Plugin zu diesem zurück. Kommt ein neuer Modus, während der schnelle Modus aktiv ist, wird er gemerkt und erst danach gesetzt. Ausnahme: `0` (Eco Plus, z.B. Urlaub) wird immer sofort gesetzt.

**Grenzen:** Die Reaktionszeit hängt vom GPS-Intervall des Trackers ab (Smart = 60 s). Liegt ein Teil des Gartens nah an der Zone, lösen Vorwarnung und schneller Modus auch dort aus. Die Abstände deshalb an das eigene Grundstück anpassen, `dist_alarm_m` in Loxone mitloggen hilft dabei.

## Technik

- Python-Daemon (`bin/weenect.py`) als Benutzer `loxberry`, mit Watchdog per Cron alle 5 min.
- Weenect-API v5 (`api.weenect.com/v5`) für Befehle, Modi und Zonen. Telemetrie kommt über API v4 (`apiv4.weenect.com/v4`) mit v5 als Fallback.
- Log: `/opt/loxberry/log/plugins/weenect/weenect.log` (auch auf der Plugin-Seite sichtbar).

## Lizenz

MIT, siehe [LICENSE](LICENSE).
