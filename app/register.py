"""Selbst registrieren (seit v0.20.0), seit 0.88.0 mit bestaetigter Mailadresse:

1. /registrieren merkt sich den Antrag in registrierungen.json und schickt einen Link an die Adresse. Noch kein Login,
   kein belegter Name, kein Platz in der Warteliste, keine Mail an die Admins.
2. Der Knopf hinter dem Link (TTL) legt den GESPERRTEN Login an ("pending": true); die Oberadmins bekommen eine Mail und
   schalten ihn im Admin-Bereich frei („✅ Freischalten“). Der Login bekommt nur die App, auf der er beantragt wurde.

Bremsen: Honeypot-Feld, IP_MAX Antraege je IP und Stunde (IPv6: je /64-Netz), MAILS_PER_ADDR Mails je Adresse und Tag,
MAILS_PER_HOUR insgesamt, MAX_OPEN gemerkte Antraege (die aeltesten fallen heraus), MAX_PENDING bestaetigte Antraege."""

import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import threading
import time

import admin
import auth
import rechtliches

log = logging.getLogger("rideanalyzer")

IP_MAX, IP_WINDOW = 3, 3600
ATTEMPT_MAX = 10   # Versuche je IP und Stunde insgesamt (auch abgelehnte) – sonst Login-Namen raten ohne Bremse
MAX_PENDING = 20
NOTE_MAX = 300
TTL = 48 * 3600          # so lange gilt der Link; danach ist der Antrag samt Mail und IP geloescht (rechtliches.py)
MAX_OPEN = 500
MAILS_PER_ADDR, ADDR_WINDOW = 3, 24 * 3600
MAILS_PER_HOUR = 60
_file_lock = threading.Lock()   # registrierungen.json; Reihenfolge immer auth.WRITE_LOCK -> _file_lock
_lock = threading.Lock()
_ip_hits = {}
_ip_tries = {}


class RegisterError(ValueError):
    pass


class MailTaken(RegisterError):
    """Mailadresse gehoert schon einem Login (0.46.1): das Formular sagt dasselbe wie bei Erfolg, die Adresse bekommt
    einen Hinweis per Mail – sonst liesse sich ohne Anmeldung pruefen, wer hier Kunde ist."""
    def __init__(self, owner):
        super().__init__("Mailadresse schon vergeben")
        self.owner = owner


class Invalid(Exception):
    """Link unbekannt, abgelaufen oder schon benutzt."""


def _net(ip):
    """IPv6-Anschluesse haben ein ganzes /64-Netz – das zaehlt als eine Adresse."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network((a, 64), strict=False)) if a.version == 6 else ip


def ip_throttled(ip):
    """Zaehlt nur erfolgreiche Antraege (note_ip), Tippfehler im Formular kosten nichts."""
    ip = _net(ip)
    now = time.time()
    with _lock:
        hits = [t for t in _ip_hits.get(ip, []) if now - t < IP_WINDOW]
        _ip_hits[ip] = hits
        return len(hits) >= IP_MAX


def attempt_throttled(ip):
    """Jeder Versuch zaehlt (pruefen und zaehlen in einem Schritt)."""
    ip = _net(ip)
    now = time.time()
    with _lock:
        tries = [t for t in _ip_tries.get(ip, []) if now - t < IP_WINDOW]
        if len(tries) >= ATTEMPT_MAX:
            _ip_tries[ip] = tries
            return True
        tries.append(now)
        _ip_tries[ip] = tries
        return False


def note_ip(ip):
    with _lock:
        _ip_hits.setdefault(_net(ip), []).append(time.time())


def pending_count():
    return sum(1 for u in auth.users().values() if u.get("pending"))


# ---------------------------------------------------------------- gemerkte Antraege (noch nicht bestaetigt)
def _file():
    return os.path.join(os.environ.get("DATA_DIR", "/data"), "registrierungen.json")


def _load():
    try:
        with open(_file(), encoding="utf-8") as f:
            d = json.load(f)
        return {"open": dict(d["open"]), "sent": list(d["sent"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"open": {}, "sent": []}


def _save(d):
    tmp = _file() + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:   # Passwort-Hashes
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, _file())


def _fresh(d):
    """Ohne abgelaufene Antraege und alte Zeitstempel."""
    now = time.time()
    return {"open": {k: v for k, v in d["open"].items() if v["exp"] > now}, "sent": [s for s in d["sent"] if now - s[0] < ADDR_WINDOW]}


def _hash(s):
    return hashlib.sha256((s or "").encode()).hexdigest()


def cleanup():
    """Abgelaufene Antraege loeschen -> True, wenn etwas weg ist."""
    with _file_lock:
        d = _load()
        new = _fresh(d)
        if new == d:
            return False
        _save(new)
    return True


def cleanup_loop():
    while True:
        time.sleep(600)
        try:
            cleanup()
        except Exception:   # der Aufraeumer darf nie sterben
            log.exception("Aufraeumen der Registrierungen")


def forget(pred):
    """Antraege aller Namen mit pred(name) und die Mengenbremse vergessen (QA-Seed) -> True, wenn geaendert."""
    with _file_lock:
        d = _load()
        new = {"open": {k: v for k, v in d["open"].items() if not pred(v["name"])}, "sent": []}
        if new == d:
            return False
        _save(new)
    return True


def _note_mail(d, mail):
    """Mail zaehlen -> False, wenn diese Adresse heute schon genug bekommen hat; wirft RegisterError bei zu vielen insgesamt."""
    now, key = time.time(), _hash(mail.lower())
    if sum(1 for s in d["sent"] if s[1] == key) >= MAILS_PER_ADDR:
        return False
    if sum(1 for s in d["sent"] if now - s[0] < 3600) >= MAILS_PER_HOUR:
        raise RegisterError("Gerade kommen sehr viele Anfragen – bitte in einer Stunde nochmal versuchen.")
    d["sent"].append([now, key])
    return True


def mail_allowed(mail):
    """Fuer den Hinweis an schon vergebene Adressen: gleiche Bremse wie beim Bestaetigungslink."""
    with _file_lock:
        d = _fresh(_load())
        ok = _note_mail(d, mail)
        _save(d)
    return ok


def unconfirmed_ok(user, pw):
    """Antrag liegt vor, Link noch nicht bestaetigt, Passwort stimmt? (nur dann verraet die Anmeldeseite den Status)"""
    name = (user or "").strip().lower()
    with _file_lock:
        hashes = [v["hash"] for v in _fresh(_load())["open"].values() if v["name"] == name]
    return bool(pw) and any(auth.hash_ok(pw, h) for h in hashes[-3:])


# ---------------------------------------------------------------- Antrag und Bestaetigung
def _name_free(data, name):
    if name in data:
        raise RegisterError("Den Benutzernamen gibt es schon – bitte einen anderen wählen.")


def _mail_free(data, mail):
    owner = next((n for n, u in data.items() if (u.get("mail") or "").lower() == mail.lower()), None)
    if owner:
        raise MailTaken(owner)


def request(name, mail, pw, pw2, note, app, ip, terms=False):
    """Prueft und merkt den Antrag -> Token fuer den Link, None bei zu vielen Mails an diese Adresse; wirft RegisterError
    mit Text fuer das Formular."""
    name = (name or "").strip().lower()
    mail = (mail or "").strip()
    note = re.sub(r"\s+", " ", (note or "")).strip()[:NOTE_MAX]
    if not re.match(admin.NAME_RE, name):
        raise RegisterError("Benutzername: 2–32 Kleinbuchstaben oder Ziffern, ohne Leer- und Sonderzeichen.")
    if not mail or not re.match(admin.MAIL_RE, mail):
        raise RegisterError("Bitte eine gültige Mailadresse angeben – darüber kommt die Freischaltung.")
    if admin.pw_problem(pw):
        raise RegisterError(admin.pw_problem(pw))
    if pw != pw2:
        raise RegisterError("Die beiden Passwörter sind verschieden.")
    if not terms:
        raise RegisterError("Bitte stimme den Nutzungsbedingungen zu.")
    if app not in admin.APPS:
        raise RegisterError("Unbekannte App.")
    data = auth.read_disk()
    _name_free(data, name)
    h = auth.hash_pw(pw)     # vor der Mail-Pruefung: die Antwortzeit verraet sonst, ob es die Adresse schon gibt
    _mail_free(data, mail)
    tok = secrets.token_urlsafe(32)
    with _file_lock:
        d = _fresh(_load())
        if not _note_mail(d, mail):
            return None
        d["open"][_hash(tok)] = {"name": name, "mail": mail, "hash": h, "note": note, "app": app, "ip": ip, "exp": time.time() + TTL,
                                 "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "terms": rechtliches.NUTZUNG_STAND}
        for k in list(d["open"])[:-MAX_OPEN]:
            del d["open"][k]
        _save(d)
    return tok


def confirm(tok):
    """Legt den gesperrten Login an und verbraucht den Link -> Antrag; wirft Invalid oder RegisterError."""
    key = _hash(tok)
    with auth.WRITE_LOCK, _file_lock:
        d = _fresh(_load())
        a = d["open"].get(key)
        if not a:
            raise Invalid()
        data = auth.read_disk()
        _name_free(data, a["name"])
        _mail_free(data, a["mail"])
        if sum(1 for u in data.values() if u.get("pending")) >= MAX_PENDING:   # Link bleibt gueltig
            raise RegisterError("Gerade liegen zu viele offene Anfragen vor – bitte öffne den Link später noch einmal.")
        data[a["name"]] = {"hash": a["hash"], "apps": [a["app"]], "mail": a["mail"], "locked": True, "pending": True,
                           "registered": a["at"], "pw_changed": a["at"], **({"note": a["note"]} if a["note"] else {}),
                           **({"terms": a["terms"]} if a.get("terms") else {})}   # Antraege von vor 0.89.3 haben keine
        auth.save_users(data)
        d["open"] = {k: v for k, v in d["open"].items() if v["mail"].lower() != a["mail"].lower()}
        _save(d)
    return a
