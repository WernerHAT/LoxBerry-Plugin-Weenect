# Changelog

## 0.5.0 (14.12.2026)
- Neuer Befehl `alarm` (1/0): Alarmzonen-Automatik aus Loxone freigeben oder sperren, z.B. nur bei Dunkelheit
- Beim Sperren: laufendes Alarm-Blinken aus, Modus zurück; beim Freigeben in der Zone: sofort blinken
- Modus aus Loxone (`interval`) ist der Grundmodus; der schnelle Modus in Zonennähe kehrt zu ihm zurück, statt ihn zu überschreiben
- MQTT: `alarm_armed`

## 0.4.0 (14.12.2026)
- Vorwarnabstand zur Alarmzone (mit GPS-Genauigkeit und Hysterese)
- Schneller Trackermodus in Zonennähe, danach Rückkehr zum vorherigen Modus
- Neue MQTT-Werte: `dist_alarm_m`, `alarm_active`

## 0.3.x
- Alarmzone: Blinken beim Betreten, Nachtriggern, Limit pro Aufenthalt, Licht aus beim Verlassen
- `*` = alle Gefahrenzonen; Zonen aus Weenect-API v5 (Polygon/Kreis)

## 0.2.x
- Umstellung der Befehle auf Weenect-API v5: Trackermodi Smart/Eco/Eco Plus/Active, Licht blinkend/dauerhaft
- API-Diagnose im Webinterface
- Fixes für LoxBerry 4 (Pfad-Platzhalter, Kollision mit globaler `$cfg`)

## 0.1.0
- Erste Version: Akku/Position per MQTT, Befehle per HTTP/MQTT
