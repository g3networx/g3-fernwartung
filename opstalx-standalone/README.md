# OpsTalX-Kalenderintegration

Outlook und Thunderbird reservieren eine OpsTalX-Konferenz für einen Kalendertermin und fügen den HTTPS-Beitrittslink in die Beschreibung ein. Der vorhandene Kundenlogin kontrolliert Reservierung und Moderation. Der Einladungslink enthält das E2EE-Geheimnis im URL-Fragment.

## Labor

Mit Python, Flask, Pillow und den Browser-Testabhängigkeiten erstellt `calendar/build.py` die Outlook-Dateien und das Thunderbird-XPI. `calendar/lab.py` bindet den Testdienst an die Loopback-Schnittstelle. `calendar/test_calendar.py` deckt die Terminbearbeitung, die Berechtigungen und die Raumreservierung ab.

Die Outlook-Web-Integration wurde am 15. Dezember 2026 mit einem Exchange-Kalender geprüft. Der Beitrittslink blieb nach erneutem Öffnen des Termins erhalten. Der Termin wurde anschließend gelöscht. Thunderbird 162 wurde mit dem klassischen Termin-Editor geprüft.

## Verteilung

Outlook verwendet das persönliche oder administrativ bereitgestellte XML-Manifest. Das Thunderbird-XPI unterstützt den klassischen Termin-Editor. Die getestete Thunderbird-Version ist 162. Für eine Veröffentlichung über die jeweiligen Verzeichnisse gelten deren eigene Prüfverfahren.

Die Reservierung öffnet fünf Minuten vor dem Termin. Termine können bis 90 Tage im Voraus reserviert werden und dürfen bis zu zwölf Stunden dauern. Bei einer Terminverschiebung muss die Konferenz neu hinzugefügt werden.

## Produktive Downloads

- Outlook verwendet das [XML-Manifest](https://linx.g3nx.net/calendar-addin/manifest.xml) für die Bereitstellung als benutzerdefiniertes Add-in. Das [Outlook-ZIP](https://linx.g3nx.net/calendar-addin/OpsTalX-Kalender-Outlook.zip) enthält das Manifest und die zugehörigen Dateien.
- In Thunderbird unter **Add-ons und Themes** das [XPI](https://linx.g3nx.net/calendar-addin/OpsTalX-Kalender-Thunderbird.xpi) über **Add-on aus Datei installieren** hinzufügen. Mit Thunderbird 162 wurden auch die dauerhafte Installation und der Neustart geprüft.

Der Kalenderdienst läuft auf beiden TalX-Knoten und verwendet einen eigenen Namensraum im TalX-Quorum.
