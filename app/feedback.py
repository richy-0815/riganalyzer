"""Rueckmeldungen aus der App (seit v0.35.0): nur angemeldet, je App getrennt, Bremse je Login und Tag.

Liegt in DATA_DIR/feedback.json. Jede neue Rueckmeldung geht als Mail an mail2telegram auf dem Server (Alarm-Kanal) –
im Hintergrund, ein Fehler beim Versand stoert das Speichern nie."""

import datetime as dt
import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid

import mailer

log = logging.getLogger("feedback")

TO = os.environ.get("FEEDBACK_NOTIFY_TO", "telegram@app.internal")
KINDS = {"fehler": "Fehler", "idee": "Idee", "lob": "Lob", "sonstiges": "Sonstiges"}
APP = {"rig": "RigAnalyzer", "ride": "RideAnalyzer"}
MIN_TEXT, MAX_TEXT, MAX_PAGE = 3, 4000, 200
PER_DAY = 10
_lock = threading.Lock()

# Anhaenge: Screenshot oder Textdatei. Bilder werden neu gespeichert (ohne EXIF/GPS),
# Text als UTF-8. Typ nach Inhalt, nicht nach Endung.
MAX_FILES = 3
MAX_IMAGE = 5 * 1024 * 1024
MAX_TEXTFILE = 200 * 1024
MAX_PIXELS = 40_000_000
TEXT_EXT = (".txt", ".log")
TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "txt": "text/plain; charset=utf-8"}
_AID = re.compile(r"[0-9a-f]{8}")


class FeedbackError(ValueError):
    """Eingabe ungueltig (422)."""


class TooMany(Exception):
    """Tagesgrenze erreicht (429)."""


def _path():
    return os.path.join(os.environ.get("DATA_DIR", "/data"), "feedback.json")


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []


def _save(items):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _files_dir(fid=None):
    base = os.path.join(os.environ.get("DATA_DIR", "/data"), "feedback-files")
    return os.path.join(base, fid) if fid else base


def _clean_name(name, ext):
    """Anzeigename: ohne Pfad und Steuerzeichen, gekuerzt, Endung passend zum echten Typ."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    stem = os.path.splitext(name)[0][:80] or "anhang"
    return f"{stem}.{ext}"


def _image(raw):
    """-> (ext, bytes) neu gespeichert ohne Metadaten, None wenn es kein PNG/JPEG/WebP ist."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        ext, fmt = "png", "PNG"
    elif raw[:3] == b"\xff\xd8\xff":
        ext, fmt = "jpg", "JPEG"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext, fmt = "webp", "WEBP"
    else:
        return None
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format != fmt:
                raise FeedbackError("Das Bild ist beschädigt oder kein PNG/JPEG/WebP.")
            if im.width * im.height > MAX_PIXELS:
                raise FeedbackError("Das Bild ist zu groß (Pixel).")
            im = ImageOps.exif_transpose(im)   # Drehung uebernehmen, bevor EXIF wegfaellt
            if fmt == "JPEG" and im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            out = io.BytesIO()
            opts = {"quality": 90} if fmt in ("JPEG", "WEBP") else {"optimize": True}
            im.save(out, fmt, **opts)   # ohne exif=/pnginfo= -> keine Metadaten
    except FeedbackError:
        raise
    except Exception:   # noqa: BLE001 – kaputte Bilder sind Eingabefehler
        raise FeedbackError("Das Bild ist beschädigt oder kein PNG/JPEG/WebP.") from None
    return ext, out.getvalue()


def _text(raw):
    """-> UTF-8-Bytes, None wenn es keine Textdatei ist (Nullbytes)."""
    if b"\x00" in raw:
        return None
    try:
        txt = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        txt = raw.decode("cp1252", errors="replace")
    return txt.encode("utf-8")


def check_files(files):
    """[(name, bytes)] -> [{name, ext, data}] gepruefte Anhaenge. FeedbackError bei falschem Typ oder zu gross."""
    files = [f for f in (files or []) if f[1]]
    if len(files) > MAX_FILES:
        raise FeedbackError(f"Höchstens {MAX_FILES} Anhänge.")
    out = []
    for name, raw in files:
        shown = _clean_name(name, "x")[:-2]
        if len(raw) > MAX_IMAGE:
            raise FeedbackError(f"„{shown}“ ist zu groß (Bilder bis {MAX_IMAGE // 1024 // 1024} MB).")
        img = _image(raw)
        if img:
            ext, data = img
        elif str(name or "").lower().endswith(TEXT_EXT):
            if len(raw) > MAX_TEXTFILE:
                raise FeedbackError(f"„{shown}“ ist zu groß (Textdateien bis {MAX_TEXTFILE // 1024} KB).")
            data = _text(raw)
            if data is None:
                raise FeedbackError(f"„{shown}“ ist keine Textdatei.")
            ext = "txt"
        else:
            raise FeedbackError(f"„{shown}“: nur Bilder (PNG, JPEG, WebP) oder Textdateien (.txt, .log).")
        out.append({"name": _clean_name(name, ext), "ext": ext, "data": data})
    return out


def _write_files(fid, checked):
    """Gepruefte Anhaenge ablegen -> Liste fuer den Eintrag."""
    if not checked:
        return []
    d = _files_dir(fid)
    os.makedirs(d, exist_ok=True)
    meta = []
    for f in checked:
        aid = uuid.uuid4().hex[:8]
        with open(os.path.join(d, f"{aid}.{f['ext']}"), "wb") as fh:
            fh.write(f["data"])
        meta.append({"id": aid, "name": f["name"], "type": f["ext"], "size": len(f["data"])})
    return meta


def remove_files(fid):
    """Anhaenge einer Rueckmeldung loeschen -> True, wenn es welche gab."""
    if not re.fullmatch(r"[0-9a-f]{12}", str(fid or "")):
        return False
    d = _files_dir(fid)
    if os.path.isdir(d) and not os.path.islink(d):
        shutil.rmtree(d, ignore_errors=True)
        return True
    return False


def attachment(app, fid, aid):
    """-> (Pfad, Anzeigename, Content-Type) eines Anhangs dieser App, None wenn es ihn nicht gibt."""
    if not _AID.fullmatch(str(aid or "")):
        return None
    with _lock:
        hit = next((x for x in _load() if x["id"] == fid and x["app"] == app), None)
    a = next((a for a in (hit or {}).get("attachments", []) if a["id"] == aid), None)
    if a is None or a["type"] not in TYPES:
        return None
    path = os.path.join(_files_dir(fid), f"{aid}.{a['type']}")
    return (path, a["name"], TYPES[a["type"]]) if os.path.isfile(path) else None


def _async(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True, name="feedback").start()


def _notify(entry, mail):
    subj = f"💬 Rückmeldung von {entry['user']} ({APP.get(entry['app'], entry['app'])}) – {KINDS[entry['kind']]}"
    att = entry.get("attachments") or []
    body = entry["text"] + "\n\n" + " · ".join(x for x in (
        f"Seite {entry['page']}" if entry.get("page") else "",
        f"📎 {len(att)} {'Anhang' if len(att) == 1 else 'Anhänge'}: " + ", ".join(a["name"] for a in att) if att else "",
        f"Antwort an {mail}" if mail else "ohne Mailadresse") if x)
    try:
        mailer.send(TO, subj, body)
    except Exception as err:   # noqa: BLE001 – Versand ist Zusatz
        log.warning("Rueckmeldung nicht gemeldet: %s", err)


def add(user, app, kind, text, page="", mail=None, now=None, files=None):
    """Rueckmeldung pruefen, speichern, melden -> Eintrag. FeedbackError bei ungueltiger Eingabe, TooMany ab der 11. am Tag.
    files: [(Dateiname, Bytes)] – Screenshot oder Textdatei."""
    now = now or dt.datetime.now()
    text = (text or "").strip() if isinstance(text, str) else ""
    if kind not in KINDS:
        raise FeedbackError("Bitte eine Art wählen: Fehler, Idee, Lob oder Sonstiges.")
    if not MIN_TEXT <= len(text) <= MAX_TEXT:
        raise FeedbackError(f"Bitte {MIN_TEXT} bis {MAX_TEXT} Zeichen schreiben.")
    # einzeilig, ohne Steuerzeichen (landet im Ticket-Kopf)
    page = " ".join("".join(c if c.isprintable() else " " for c in page).split())[:MAX_PAGE] if isinstance(page, str) else ""
    checked = check_files(files)   # Bilder neu kodieren – ausserhalb der Sperre
    entry = {"id": uuid.uuid4().hex[:12], "t": now.isoformat(timespec="seconds"), "user": user, "app": app,
             "kind": kind, "text": text, "page": page, "done": False}
    with _lock:
        items = _load()
        today = now.date().isoformat()
        if sum(1 for x in items if x["user"] == user and x["t"].startswith(today)) >= PER_DAY:
            raise TooMany()
        if checked:
            try:
                entry["attachments"] = _write_files(entry["id"], checked)
            except OSError:
                remove_files(entry["id"])
                raise
        items.append(entry)
        try:
            _save(items)
        except BaseException:
            remove_files(entry["id"])
            raise
    _async(_notify, entry, mail)
    return entry


def items(app):
    """Alle Rueckmeldungen einer App, neueste zuerst."""
    with _lock:
        return sorted((x for x in _load() if x["app"] == app), key=lambda x: x["t"], reverse=True)


def set_done(app, fid, done):
    """Haken setzen/entfernen -> True, wenn es die Rueckmeldung in dieser App gibt."""
    with _lock:
        lst = _load()
        hit = next((x for x in lst if x["id"] == fid and x["app"] == app), None)
        if hit is None:
            return False
        hit["done"] = bool(done)
        _save(lst)
        return True


def set_ticket(app, fid, on):
    """Als Ticket vormerken (ticket="vorgemerkt") bzw. Vormerkung entfernen -> True, wenn es die Rueckmeldung gibt.
    Das Issue legt der Rueckmeldungs-Abgleich auf dem Mac an (seit v0.39.0)."""
    with _lock:
        lst = _load()
        hit = next((x for x in lst if x["id"] == fid and x["app"] == app), None)
        if hit is None:
            return False
        if on:
            hit["ticket"] = "vorgemerkt"
        else:
            hit.pop("ticket", None)
        _save(lst)
        return True


class NotDone(Exception):
    """Rueckmeldung ist noch nicht abgehakt – erst erledigt, dann loeschen (409, seit v0.43.0)."""


def delete(app, fid):
    """Eine abgehakte Rueckmeldung dieser App loeschen -> geloeschter Eintrag, None wenn es sie nicht gibt.
    NotDone, wenn sie noch offen ist. Ein angelegtes Ticket bleibt bestehen (Kosten haengen am Ticket)."""
    with _lock:
        lst = _load()
        hit = next((x for x in lst if x["id"] == fid and x["app"] == app), None)
        if hit is None:
            return None
        if not hit.get("done"):
            raise NotDone()
        _save([x for x in lst if x is not hit])
    remove_files(fid)
    return hit


def delete_done(app):
    """Alle abgehakten Rueckmeldungen dieser App loeschen -> Anzahl. Offene und die der anderen App bleiben."""
    with _lock:
        lst = _load()
        keep = [x for x in lst if x["app"] != app or not x.get("done")]
        gone = [x["id"] for x in lst if x["app"] == app and x.get("done")]
        if gone:
            _save(keep)
    for fid in gone:
        remove_files(fid)
    return len(gone)
