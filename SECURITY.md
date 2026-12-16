# Sicherheitslücken melden

Chronicle hält Incident-Daten, Anhänge und Zugangsdaten. Meldungen zu Schwachstellen sind willkommen und
werden vertraulich behandelt.

## Meldeweg

**Bitte keine Sicherheitslücke als öffentliches Issue anlegen.** Ein öffentliches Issue ist für alle lesbar,
bevor eine Korrektur bereitsteht — bei einem Werkzeug für Vorfallsdaten ist das selbst ein Vorfall.

Stattdessen einer dieser Wege:

1. **GitHub Private Vulnerability Reporting** über den Reiter *Security* → *Report a vulnerability* dieses
   Repositories. Das ist der bevorzugte Weg: der Bericht ist privat, und die Korrektur lässt sich dort
   gemeinsam abstimmen.
2. Falls das nicht möglich ist: den Repository-Owner direkt kontaktieren, GitHub-Profil von
   [@JoePhanDro](https://github.com/JoePhanDro).

Hilfreich in der Meldung: betroffene Stelle (Datei, Route, Version oder Commit), Auswirkung, und — wenn
vorhanden — eine Reproduktion ohne echte Vorfallsdaten.

## Was unterstützt wird

Es gibt keine Release-Linien und keine gepflegten älteren Stände. Unterstützt wird ausschließlich der
aktuelle Stand des Branches `main`; `chronicle/__init__.py` bleibt bis zur ersten Veröffentlichung bei
`0.1.0`. Sicherheitskorrekturen landen auf `main`, ältere Commits erhalten keine Patches.

## Was danach passiert

- **Eingang:** Bestätigung innerhalb von 5 Werktagen.
- **Erste Einschätzung:** innerhalb von 10 Werktagen, mit Schweregrad und geplantem Vorgehen.
- **Angenommene Meldung:** Korrektur auf `main`; auf Wunsch ohne Nennung des Meldenden. Ist die Lücke bereits
  öffentlich oder wird aktiv ausgenutzt, wird die Korrektur sofort veröffentlicht, ohne Vorankündigung.
- **Abgelehnte Meldung:** Begründung, warum das Verhalten beabsichtigt ist (beispielsweise die bewusst
  fehlende Verschlüsselung der Einträge, siehe [ADR 0024](docs/adr/0024-verschluesselung-der-eintraege.md)).
- **Bekanntgabe:** nach der Korrektur, mit Danksagung, wenn die meldende Person genannt werden möchte.

Bitte die Korrektur nicht selbst öffentlich machen, solange sie nicht auf `main` liegt.

## Umfang

Zum Umfang gehören der Server (`chronicle/`), die CLI, das Datenformat und die mitgelieferten
Konfigurationsdateien. Dazu zählen insbesondere Umgehungen von Anmeldung, Rollen und CSRF-Schutz,
Pfad-Ausbrüche im Schreibpfad, das Auslesen von Anhängen ohne Berechtigung und das Ausführen von Code über
eingespielte Topic-Dateien.

Nicht zum Umfang gehören: Fehlkonfiguration der eigenen Umgebung (etwa ein frei zugänglicher Datenordner),
Berichte über fehlende Sicherheitsheader, die im Betrieb der Reverse Proxy setzt
(siehe [docs/betrieb-tls.md](docs/betrieb-tls.md)), und Ergebnisse reiner Schwachstellen-Scanner ohne
nachvollziehbare Auswirkung.

## Sicherheit beim Beitragen

Regeln für Beiträge — Geheimnisse, Pinning von Abhängigkeiten, CDN-Skripte — stehen in
[CONTRIBUTING.md](CONTRIBUTING.md) im Abschnitt „Sicherheit".
