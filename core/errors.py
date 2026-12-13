"""
QurbanFlow – Fehlerklassen

UserFacingError: Fehler, deren Text ohne technische Details direkt
an den Telegram-Nutzer gezeigt werden darf (z.B. "Schlachtungsvideo 2 ist beschädigt").
Alle anderen Fehler werden nur geloggt; der Nutzer bekommt eine allgemeine Meldung
mit Fehler-Code.
"""


class UserFacingError(Exception):
    """Fehler mit einer verständlichen Meldung für den Nutzer."""
