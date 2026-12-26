"""Zustimmung zu den Nutzungsbedingungen fuer bestehende Logins (0.89.4).

Neue Logins haken sie bei der Registrierung an (register.py). Alle anderen – aeltere, vom Admin angelegte oder solche mit
einer frueheren Fassung – fragt die Seite /zustimmung einmal (main.headers leitet Seitenaufrufe im Browser dorthin).
"""
import hashlib
import hmac

import auth
import rechtliches

# Ohne Zustimmung weiter erreichbar: eigene Daten ansehen/herunterladen und um Loeschung bitten
FREI = frozenset({"/zustimmung", "/2fa-einrichten", "/konto", "/rueckmeldung"})


def fehlt(user):
    """Hat dieser Login der aktuellen Fassung noch nicht zugestimmt?"""
    return auth.users().get(user, {}).get("terms") != rechtliches.NUTZUNG_STAND


def frueher(user):
    """Hat dieser Login schon einer aelteren Fassung zugestimmt?"""
    return bool(auth.users().get(user, {}).get("terms"))


def token(user):
    """Nachweis, dass das Formular von uns kommt. Der Proxy setzt Referrer-Policy no-referrer, der Browser schickt deshalb
    „Origin: null“ – die Herkunftspruefung allein wuerde jeden abweisen."""
    return hmac.new(auth._key(), f"zustimmung|{user}|{rechtliches.NUTZUNG_STAND}".encode(), hashlib.sha256).hexdigest()


def token_ok(user, value):
    return hmac.compare_digest(token(user).encode(), str(value).encode())


def speichern(user):
    with auth.WRITE_LOCK:
        data = auth.read_disk()
        if user in data:
            data[user] = {**data[user], "terms": rechtliches.NUTZUNG_STAND}
            auth.save_users(data)
