"""
AssetDesk - Office Hardware Inventory
Python backend (standard library only, no pip install needed).

Run:   python server.py            (then open http://localhost:8000)
       python server.py 9000       (use another port)

MongoDB Atlas (optional): put your connection string in .env as MONGODB_URI=... (or set the
       MONGODB_URI environment variable, as on Vercel) and run  pip install -r requirements.txt.
       Then every record is stored in Atlas (database "assetdesk": assets, people, movements, ...,
       users) and invoice files as binary data in the "invoice_files" collection. Without it, ./data is used.

Vercel: api/index.py imports the WSGI "app" defined at the end of this file; vercel.json builds the React
       app (frontend/) and sends /api/* here. Set MONGODB_URI (and SECRET_KEY) in Vercel > Environment Variables.

- Serves the React frontend from ./static
- Stores all inventory data in ./data/data.json (created from ./data/demo_data.json on first run)
- Every rule (IDs, statuses, assignments, repairs, validation, reports, Excel export) lives here.
- Reports: GET /api/reports (list), /api/reports/<name> (table as JSON), /api/reports/<name>.xlsx, /api/reports/all.xlsx
- Login: on MongoDB, people sign in with the userId and password of the Daily Entry Report app (collection "users" in EMPLOYEE_DB,
  only read here). Role LAB_SUPPORT is an admin, everybody else is staff (no "Manage" section). AssetDesk keeps no logins of its own.
  Only without MongoDB (trying it out on local files) there are two test accounts: admin / admin123 and staff / adv123.
- Every assignment, shift, stock transaction and maintenance record stores who made it ("by").
- Staff cannot add products directly: their Add Product becomes a request that an admin approves or rejects.
- Invoice files are stored in ./data/uploads.
- Trash: dead products (POST /api/trash) keep their full lifetime: alive period, cost, repairs and usage.
"""
import base64
import copy
import zipfile
import hashlib
import hmac
import io
import json
import secrets
import os
import re
import sys
import threading
import time
import traceback
import webbrowser
from datetime import date, datetime, timezone
from xml.sax.saxutils import escape as xml_escape
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote, unquote

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE, "static")
DATA_DIR = os.path.join(BASE, "data")
DATA_FILE = os.path.join(DATA_DIR, "data.json")
DEMO_FILE = os.path.join(BASE, "data", "demo_data.json")  # shipped with the code, read-only
USERS_FILE = os.path.join(DATA_DIR, "users.json")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
UPLOAD_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".gif": "image/gif"}
MAX_UPLOAD = 10 * 1024 * 1024  # 10 MB per invoice file (3 MB on Vercel, its request limit is 4.5 MB)


def load_env_file(path):
    """Read KEY=value lines from .env into the environment (real environment variables win)."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k.startswith("export "):
                k = k[7:].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v


load_env_file(os.path.join(BASE, ".env"))
ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL:
    MAX_UPLOAD = 3 * 1024 * 1024
MAX_BULK = 500
DEFAULT_USERS = [("admin", "Administrator", "admin", "admin123"), ("staff", "Staff", "staff", "adv123")]

STORE = "Inventory"  # where every new / returned product waits until it is assigned
STATUSES = ["Available", "Live", "Assigned", "Repair", "Dead"]
ASSIGN_ACTIONS = ["Assign to employee", "Transfer location", "Return to store"]
TX_TYPES = ["Purchase / Stock In", "Return to Store", "Stock Adjustment", "Stock Out"]
MAINT_STATUSES = ["Open", "In Progress", "Resolved"]
ASSET_CATS = ["Laptop", "Desktop Computer", "Server", "Monitor", "Printer", "Scanner", "Projector",
              "Network Switch", "Router", "UPS (Power Backup)", "Smart TV", "Biometric Device"]
COMPONENT_CATS = ["Mouse", "Keyboard", "RAM", "SSD", "HDD", "CPU", "Motherboard", "Graphics Card (GPU)",
                  "Power Supply (PSU)", "Cooling Fan", "Heat Sink", "Network Card", "Wi-Fi Adapter", "Webcam",
                  "Microphone", "Headset", "Speakers", "Display Cable (HDMI, DP, VGA)", "USB Hub",
                  "Docking Station", "Laptop Battery", "Adapter / Charger", "CMOS Battery", "Processor Cooler",
                  "Memory Card"]
CAT_RENAMES = {"Desktop / CPU": "Desktop Computer", "UPS": "UPS (Power Backup)", "Networking": "Network Switch"}

LOCK = threading.Lock()
SESSION_DAYS = 7

# ----------------------------------------------------------------- storage backend
# Files in ./data by default. With a MongoDB Atlas connection string everything goes to Atlas instead.
STORE_FILES = {"data": "data.json", "users": "users.json", "secret": "secret.key"}
MONGO_URI_FILE = os.path.join(BASE, "mongodb_uri.txt")


def _mongo_uri():
    uri = os.environ.get("MONGODB_URI", "").strip()
    if not uri and os.path.isfile(MONGO_URI_FILE):  # older versions used mongodb_uri.txt
        with open(MONGO_URI_FILE, encoding="utf-8") as f:
            uri = next((ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")), "")
    if "<" in uri or "xxxxx" in uri:  # still the example from .env
        print("MONGODB_URI in .env still has the example value; using local files until you paste your real one.")
        uri = ""
    return uri


MONGO_URI = _mongo_uri()
USE_MONGO = bool(MONGO_URI)
STORAGE_NAME = "MongoDB Atlas" if USE_MONGO else "Local files"
_MONGO = {}
_SNAP = {}   # last saved JSON of each collection, so a save only rewrites what changed


class MongoProblem(Exception):
    pass


def mongo():
    """The Atlas database (connects on first use)."""
    if "db" not in _MONGO:
        try:
            import gridfs
            import pymongo
        except ImportError:
            raise MongoProblem("pymongo is not installed. Stop the server, run:  pip install -r requirements.txt  and start it again.")
        client = pymongo.MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000, appname="AssetDesk")
        mdb = client.get_default_database(default=os.environ.get("MONGODB_DB") or "assetdesk")
        _MONGO.update(db=mdb, fs=gridfs.GridFS(mdb, collection="invoices"))
    return _MONGO["db"]


def _clean(doc):
    doc.pop("_id", None)
    doc.pop("_order", None)
    return doc


def _write_coll(name, items):
    snap = json.dumps(items, sort_keys=True, ensure_ascii=False, default=str)
    if _SNAP.get(name) == snap:
        return
    coll = mongo()[name]
    coll.delete_many({})
    if items:
        coll.insert_many([dict(x, _order=i) for i, x in enumerate(items)])
    _SNAP[name] = snap


def _read_coll(name):
    items = [_clean(d) for d in mongo()[name].find({}).sort("_order", 1)]
    _SNAP[name] = json.dumps(items, sort_keys=True, ensure_ascii=False, default=str)
    return items


def mongo_load_db():
    """Rebuild the inventory from Atlas: one collection per record type plus a "settings" document."""
    meta = mongo()["settings"].find_one({"_id": "data"})
    if not meta:
        return None
    db = json.loads(meta["settings"])
    for k in meta.get("lists", []):
        db[k] = _read_coll(k)
    return db


def mongo_save_db(db):
    lists = [k for k, v in db.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
             or k in ("assets", "people", "systems", "transactions", "maintenance", "movements", "requests")]
    for k in lists:
        _write_coll(k, db.get(k) or [])
    others = {k: v for k, v in db.items() if k not in lists}
    mongo()["settings"].replace_one({"_id": "data"}, {"_id": "data", "lists": lists,
                                    "settings": json.dumps(others, ensure_ascii=False)}, upsert=True)


def store_get(name):
    """Read a stored text document ("data", "users", "secret"); None if it does not exist yet."""
    if USE_MONGO:
        if name == "data":
            db = mongo_load_db()
            if db is None and os.path.isfile(DATA_FILE):  # first run on Atlas: bring the local data across
                with open(DATA_FILE, encoding="utf-8") as f:
                    return f.read()
            return None if db is None else json.dumps(db, ensure_ascii=False)
        if name == "users":
            users = _read_coll("users")
            if not users and os.path.isfile(USERS_FILE):
                with open(USERS_FILE, encoding="utf-8") as f:
                    return f.read()
            return json.dumps(users) if users else None
        doc = mongo()["settings"].find_one({"_id": name})
        return doc["value"] if doc else None
    path = os.path.join(DATA_DIR, STORE_FILES[name])
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def store_put(name, text):
    if USE_MONGO:
        if name == "data":
            mongo_save_db(json.loads(text))
        elif name == "users":
            _write_coll("users", json.loads(text))
        else:
            mongo()["settings"].replace_one({"_id": name}, {"_id": name, "value": text}, upsert=True)
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, STORE_FILES[name])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def upload_put(fid, raw, name=""):
    """Atlas: one document per file in "invoice_files", the file itself stored as BSON binary (data field)."""
    if USE_MONGO:
        from bson.binary import Binary
        mongo()["invoice_files"].replace_one({"_id": fid}, {
            "_id": fid, "name": name or fid, "contentType": UPLOAD_TYPES.get(os.path.splitext(fid)[1], "application/octet-stream"),
            "size": len(raw), "uploadedBy": actor(), "uploadedOn": today(), "data": Binary(raw)}, upsert=True)
        return
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with open(os.path.join(UPLOAD_DIR, fid), "wb") as f:
        f.write(raw)


def upload_get(fid):
    if USE_MONGO:
        doc = mongo()["invoice_files"].find_one({"_id": fid})
        if doc:
            return bytes(doc["data"])
        f = _MONGO["fs"].find_one({"_id": fid})  # files saved by v2.4 (GridFS)
        return f.read() if f else None
    path = os.path.join(UPLOAD_DIR, fid)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def upload_exists(fid):
    if USE_MONGO:
        return bool(mongo()["invoice_files"].count_documents({"_id": fid}, limit=1)) or _MONGO["fs"].exists(fid)
    return os.path.isfile(os.path.join(UPLOAD_DIR, fid))


def copy_local_uploads_to_mongo():
    """On Atlas: invoice files from ./data/uploads (or GridFS, used by v2.4) are copied into "invoice_files"."""
    if not USE_MONGO:
        return 0
    n = 0
    files = mongo()["invoice_files"]
    for g in list(_MONGO["fs"].find()):
        if not files.count_documents({"_id": g._id}, limit=1):
            upload_put(g._id, g.read())
            n += 1
    if not os.path.isdir(UPLOAD_DIR):
        return n
    for fid in os.listdir(UPLOAD_DIR):
        if re.match(r"^[0-9a-f]{24}\.[a-z]+$", fid) and not upload_exists(fid):
            with open(os.path.join(UPLOAD_DIR, fid), "rb") as f:
                upload_put(fid, f.read())
            n += 1
    return n


ACTOR = {"name": "", "role": ""}   # who is making the current change (set per request while LOCK is held)


def actor():
    return ACTOR["name"] or "—"


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.message = message
        self.code = code


# ----------------------------------------------------------------- users & login

def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
    return salt, h


LOGIN_COLL = "users"  # in the Daily Entry database: userId, name, role, passwordHash (bcrypt), active
LOGIN_ADMIN_ROLES = {x.strip().lower() for x in (os.environ.get("LOGIN_ADMIN_ROLES") or "LAB_SUPPORT").split(",") if x.strip()}
LOGIN_ROLES = {x.strip().lower() for x in os.environ.get("LOGIN_ROLES", "").split(",") if x.strip()}  # who else may sign in; empty = everybody
OLD_LOGINS = not USE_MONGO or os.environ.get("LOGIN_SOURCE", "").strip().lower() == "assetdesk"  # the way back in if the link breaks
_LOGIN = {}


def load_users(fresh=False):
    """Everybody who can sign in: [{username, name, role (admin / staff), hash}]. Read from the Daily Entry database and kept one
    minute, so somebody blocked there is out here soon after. The hashes stay in this file: never sent to a browser or a log."""
    if OLD_LOGINS:
        return local_users()
    if fresh or time.time() > _LOGIN.get("until", 0):
        try:
            found = list(_emp_db()[LOGIN_COLL].find({}, {"userId": 1, "code": 1, "name": 1, "role": 1, "passwordHash": 1, "active": 1}).limit(20000))
            problem = "" if found else ("Collection '%s' in '%s' is empty or not there" % (LOGIN_COLL, EMPLOYEE_DB))
        except Exception as e:
            problem = _emp_problem(e)
        if problem:
            sys.stderr.write("Daily Entry logins: %s\n" % problem)
            raise ApiError("AssetDesk cannot read the Daily Entry logins. " + problem, 503)
        users, count = [], {}
        for d in found:
            name, role = s(d.get("userId")).lower(), s(d.get("role")).lower()
            if not name or s(d.get("active")).lower() in GONE or not isinstance(d.get("passwordHash"), str):
                continue
            count[name] = count.get(name, 0) + 1
            if role in LOGIN_ADMIN_ROLES or not LOGIN_ROLES or role in LOGIN_ROLES:
                users.append({"username": name, "name": s(d.get("name")) or name, "role": "admin" if role in LOGIN_ADMIN_ROLES else "staff", "hash": d["passwordHash"], "lab": role == "lab_support", "code": s(d.get("code")),
                              "mark": hashlib.sha256(("daily|%s|%s" % (d["_id"], d["passwordHash"])).encode("utf-8")).hexdigest()})
        # a userId that is there twice signs nobody in: nothing tells which of the two is meant
        _LOGIN.update(until=time.time() + 60, users=[u for u in users if count[u["username"]] == 1])
    return _LOGIN["users"]


def local_users():
    """The two test accounts, or AssetDesk's logins from before v4.5 (left as they were; only used with LOGIN_SOURCE=assetdesk)."""
    text = store_get("users")
    if text is not None:
        return json.loads(text)
    users = []
    for u, name, role, pw in DEFAULT_USERS:
        salt, h = hash_pw(pw)
        users.append({"username": u, "name": name, "role": role, "salt": salt, "hash": h})
    store_put("users", json.dumps(users, indent=2))
    return users


def password_ok(password, u):
    if "salt" in u:
        return hmac.compare_digest(hash_pw(password, u["salt"])[1], u["hash"])
    try:
        import bcrypt
    except ImportError:
        raise ApiError("bcrypt is not installed. Stop the server, run:  pip install -r requirements.txt  and start it again.", 500)
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], u["hash"].encode("utf-8"))  # bcrypt itself only looks at 72 bytes
    except ValueError:  # not a bcrypt value
        sys.stderr.write("Daily Entry logins: the passwordHash of one login is not bcrypt\n")
        return False


_SECRET = {}


def secret_key():
    """Signs login cookies: SECRET_KEY from .env / the environment, else generated once and stored."""
    if "k" not in _SECRET:
        k = os.environ.get("SECRET_KEY", "").strip()
        if k.startswith("change-me"):  # the example value from .env
            k = ""
        k = k or store_get("secret")
        if not k:
            k = secrets.token_hex(32)
            store_put("secret", k)
        _SECRET["k"] = k
    return _SECRET["k"].encode("utf-8")


def token_sig(u, exp):
    msg = "%s|%s|%s" % (u["username"], exp, u.get("mark", u["hash"])[:16])  # a password change ends old sessions
    return hmac.new(secret_key(), msg.encode("utf-8"), hashlib.sha256).hexdigest()[:40]


def make_token(u):
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    name = base64.urlsafe_b64encode(u["username"].encode("utf-8")).decode("ascii").rstrip("=")
    return "%s.%s.%s" % (name, exp, token_sig(u, exp))


def public_user(u):
    out = {"username": u["username"], "name": u["name"], "role": u["role"]}
    return dict(out, lab=True) if u.get("lab") else out  # lab support: an admin without the Employees page and the others' months


_TRIES = {}  # wrong passwords: (username, address) -> [time, ...]


def check_login(username, password, address=""):
    name, password, now = s(username).lower(), password if isinstance(password, str) else "", time.time()
    for k in [k for k, v in _TRIES.items() if v[-1] < now - 600]:
        del _TRIES[k]
    tries = _TRIES.get((name, address), [])
    if len(tries) >= 8:
        raise ApiError("Too many wrong passwords. Wait 10 minutes and try again.", 429)
    u = next((x for x in load_users(fresh=True) if x["username"].lower() == name), None)
    if u and password and password_ok(password, u):
        _TRIES.pop((name, address), None)
        return u
    _TRIES[(name, address)] = tries + [now]
    return None


def user_for_token(token):
    """Login cookies are signed, so a login survives a server restart."""
    try:
        name, exp, sig = (token or "").split(".")
        name = base64.urlsafe_b64decode(name + "=" * (-len(name) % 4)).decode("utf-8")
        if int(exp) < time.time():
            return None
    except (ValueError, TypeError):
        return None
    for fresh in (False, True):  # a password changed a moment ago: look again before refusing
        u = next((x for x in load_users(fresh) if x["username"] == name), None)
        if u and hmac.compare_digest(token_sig(u, exp), sig):
            return u
    return None


# Parts of the API only an admin may use (the "Manage" section: employees, locations, reports, settings).
ADMIN_ONLY = {"employees", "locations", "categories", "systems", "restore", "wipe", "reset", "reports", "backup"}
STAFF_REPORTS = {"trash", "stock", "storage", "complaints"}   # reports staff may open from the Trash tab, Stock Transactions and Complaints


# ----------------------------------------------------------------- invoice uploads

def save_upload(body):
    name = os.path.basename(s(body.get("name"))) or "invoice"
    ext = os.path.splitext(name)[1].lower()
    if ext not in UPLOAD_TYPES:
        raise ApiError("Invoice must be a PDF or an image (PNG, JPG, WEBP, GIF)")
    try:
        raw = base64.b64decode(s(body.get("data")).split(",")[-1], validate=True)
    except (ValueError, TypeError):
        raise ApiError("Could not read the file")
    if not raw:
        raise ApiError("The file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ApiError("File is larger than %d MB" % (MAX_UPLOAD // (1024 * 1024)))
    fid = secrets.token_hex(12) + ext
    upload_put(fid, raw, name)
    return {"ok": True, "file": {"id": fid, "name": name}}


def upload_file(fid):
    if not re.match(r"^[0-9a-f]{24}\.[a-z]+$", fid or ""):
        raise ApiError("File not found", 404)
    raw = upload_get(fid)
    if raw is None:
        raise ApiError("File not found", 404)
    return raw


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def clean_photo(v):
    """A product photo is an uploaded file (kept in MongoDB / data/uploads like invoices) that must be an image."""
    f = clean_file(v)
    if f and os.path.splitext(f["id"])[1] not in IMAGE_EXTS:
        raise ApiError("The product photo must be an image (PNG, JPG, WEBP, GIF)")
    return f


def clean_file(v):
    """Keep only a valid {id, name} reference to an uploaded invoice file."""
    if isinstance(v, dict) and re.match(r"^[0-9a-f]{24}\.[a-z]+$", s(v.get("id"))) and upload_exists(s(v.get("id"))):
        return {"id": s(v.get("id")), "name": s(v.get("name")) or "invoice"}
    return None


# ----------------------------------------------------------------- storage

def today():
    return date.today().isoformat()


def load_db():
    text = store_get("data")
    if text is None:  # first run: start from the demo data
        with open(DEMO_FILE, encoding="utf-8") as f:
            text = f.read()
        store_put("data", text)
    db = json.loads(text)
    migrate(db)
    apply_employee_source(db)
    return db


def save_db(db):
    migrate(db)
    store_put("data", json.dumps(db, indent=2, ensure_ascii=False))


# ----------------------------------------------------------------- data rules

def cat_type(db, c):
    return db.get("catTypes", {}).get(c, "Asset")


def is_location(db, loc):
    return loc in db["labs"]


def derive_status(db, a):
    """Available = in Inventory, Live = at a location, Assigned = with an employee.
    Repair and Dead are set manually / by maintenance and are kept."""
    if a.get("status") not in ("Repair", "Dead"):
        a["status"] = "Assigned" if a.get("employee") else ("Live" if is_location(db, a.get("location")) else "Available")


def migrate(d):
    """Bring any older data file up to the current shape. Safe to run many times."""
    for k in ["categories", "people", "assets", "systems", "transactions", "maintenance", "movements", "labs", "requests",
              "storage", "storeItems", "dailyEntries", "dayStatus", "complaints"]:
        d.setdefault(k, [])
    dd = d.setdefault("dropdowns", {})
    for k, v in DEFAULT_DROPDOWNS.items():
        dd.setdefault(k, list(v))
    d.setdefault("catTypes", {})
    # Labs and office locations are one thing now: every place lives in d["labs"]; d["locations"] is only the store.
    for loc in d.get("locations", []):
        if loc != STORE and loc not in d["labs"]:
            d["labs"].append(loc)
    d["locations"] = [STORE]
    if not d["catTypes"]:
        d["categories"] = [CAT_RENAMES.get(c, c) for c in d["categories"]]
        for a in d["assets"]:
            a["category"] = CAT_RENAMES.get(a.get("category"), a.get("category"))
        for c in ASSET_CATS + COMPONENT_CATS:
            if c not in d["categories"]:
                d["categories"].append(c)
        d["categories"] = list(dict.fromkeys(d["categories"]))
        for c in d["categories"]:
            d["catTypes"][c] = "Component" if (c in COMPONENT_CATS or c == "Accessories") else "Asset"
    for c in d["categories"]:
        d["catTypes"].setdefault(c, "Asset")
    # records made before logins existed have no "by"; anything new without it is stamped in handle_api
    for k in ["movements", "transactions", "maintenance"]:
        for rec in d[k]:
            rec.setdefault("by", "")
    for a in d["assets"]:
        if a.get("status") == "Under Repair":
            a["status"] = "Repair"
        if a.get("status") == "Retired":
            a["status"] = "Dead"
        if not a.get("condition"):
            a["condition"] = "Not Working" if a.get("status") in ("Repair", "Dead") else "Working"
        if "warrantyYears" not in a:  # older data kept an end date: turn it into years from the purchase date
            a["warrantyYears"] = years_between(a.get("purchaseDate"), a.get("warranty"))
            start = to_date(a.get("purchaseDate"))
            a["warranty"] = add_years(start, a["warrantyYears"]).isoformat() if start and a["warrantyYears"] else ""
        derive_status(d, a)
        prune_systems(d, a)  # drop stale system parts left behind by older versions
        if a.get("status") == "Dead" and not a.get("deadDate"):
            moves = [m.get("date") for m in d["movements"] if m.get("assetId") == a["id"] and m.get("date")]
            a["deadDate"] = max(moves) if moves else (a.get("purchaseDate") or today())


def next_product_id(db, pcat):
    prefix = "CMP-" if pcat == "COMPONENT" else "AST-"
    rx = re.compile("^" + prefix + r"(\d+)$")
    nums = [int(m.group(1)) for a in db["assets"] for m in [rx.match(a.get("id", ""))] if m]
    return prefix + str(max([1000] + nums) + 1)


def find_asset(db, asset_id):
    for a in db["assets"]:
        if a["id"] == asset_id:
            return a
    raise ApiError("Product not found", 404)


def find_person(db, name=None, pid=None):
    for p in db["people"]:
        if (name is not None and p["name"] == name) or (pid is not None and p["id"] == pid):
            return p
    return None


def place_of(a):
    return a["employee"] + " · " + a["location"] if a.get("employee") else a.get("location", "")


def sync_repair(db, asset_id):
    """An open / in-progress case puts the product in Repair (Not Working); closing the last one restores it."""
    a = next((x for x in db["assets"] if x["id"] == asset_id), None)
    if not a or a.get("status") == "Dead":
        return
    open_case = any(m["assetId"] == asset_id and m["status"] != "Resolved" for m in db["maintenance"])
    if open_case:
        a["status"] = "Repair"
        a["condition"] = "Not Working"
    elif a.get("status") == "Repair":
        a["condition"] = "Working"
        a["status"] = ""
        derive_status(db, a)


def s(v):
    return str(v if v is not None else "").strip()


def num(v):
    try:
        return float(v) if "." in str(v) else int(v or 0)
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------- field checks (the forms check the same things first)
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,29}$")
QTY_RE = re.compile(r"^(na|n/a|nil|\d+(\.\d+)?(\s*(&|\+|,|x)\s*\d+)*\s*[a-z.]{0,12})$", re.I)
QTY_HELP = "Quantity must be a number (5, 4 & 2, 10 pcs) or NA"
ITEM_CONDITIONS = ["Working", "Not Working", "New", "Empty"]


def check_text(v, label, max_len=120, required=False):
    v = s(v)
    if required and not v:
        raise ApiError("%s is required" % label)
    if len(v) > max_len:
        raise ApiError("%s is too long (at most %d characters)" % (label, max_len))
    return v


def check_date(v, label, required=False, future=False):
    v = s(v)
    if not v:
        if required:
            raise ApiError("%s is required" % label)
        return ""
    d = to_date(v) if re.match(r"^\d{4}-\d{2}-\d{2}$", v) else None
    if not d or d.year < 1980:
        raise ApiError("%s is not a valid date" % label)
    if not future and v > today():
        raise ApiError("%s cannot be in the future" % label)
    return v


def check_amount(v, label):
    """A cost: empty means 0; text and negative numbers are refused."""
    if s(v) == "":
        return 0
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ApiError("%s must be a number" % label)
    if not 0 <= n <= 1e9:
        raise ApiError("%s must be between 0 and 1,000,000,000" % label)
    return num(v)


def check_whole(v, label, lo, hi):
    if not re.match(r"^\d{1,9}$", s(v)) or not lo <= int(s(v)) <= hi:
        raise ApiError("%s must be a whole number from %d to %s" % (label, lo, "{:,}".format(hi)))
    return int(s(v))


def check_product(db, a, body, old=None):
    """Checks for one product. When editing, a value that was not changed is left alone, so old records stay editable."""
    changed = lambda k: old is None or s(a.get(k)) != s(old.get(k))
    if changed("name"):
        check_text(a["name"], "Product name", 120, True)
    for k, label in (("brand", "Brand"), ("model", "Model"), ("serial", "Serial number"), ("vendor", "Vendor"), ("invoice", "Invoice number")):
        if changed(k):
            check_text(a.get(k), label, 80)
    if changed("notes"):
        check_text(a.get("notes"), "Notes", 1000)
    if changed("purchaseDate"):
        check_date(a.get("purchaseDate"), "Purchase date")
    if "purchaseCost" in body and (old is None or s(body["purchaseCost"]) != s(old.get("purchaseCost"))):
        check_amount(body["purchaseCost"], "Purchase cost")
    if a.get("serial") and changed("serial"):
        twin = next((x for x in db["assets"] if s(x.get("serial")).lower() == a["serial"].lower() and x["id"] != a["id"]), None)
        if twin:
            raise ApiError("Serial number %s is already used by %s (%s)" % (a["serial"], twin["id"], twin["name"]))


# ----------------------------------------------------------------- products

PRODUCT_FIELDS = ["name", "category", "brand", "model", "serial", "purchaseDate", "vendor", "invoice", "notes"]
MAX_WARRANTY_YEARS = 20


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def years_between(start, end):
    a, b = to_date(start), to_date(end)
    return max(0, round((b - a).days / 365.25)) if a and b else 0


def warranty_state(a):
    left = days_to(a.get("warranty")) if a.get("warranty") else None
    return "No warranty" if left is None else ("Expired" if left < 0 else "Active")


def apply_warranty(a, body, old=None):
    """Warranty is kept as a number of years that starts on the purchase date. The end date
    ("warranty") is worked out from it and only used inside the app (expiry alerts, trash report)."""
    if "warrantyYears" in body:
        try:
            years = int(float(body.get("warrantyYears") or 0))
        except (TypeError, ValueError):
            raise ApiError("Warranty must be a number of years")
    elif old is not None:
        years = int(old.get("warrantyYears") or 0)
    else:  # older clients sent an end date
        years = years_between(a.get("purchaseDate"), body.get("warranty"))
    if years < 0 or years > MAX_WARRANTY_YEARS:
        raise ApiError("Warranty must be between 0 and %d years" % MAX_WARRANTY_YEARS)
    start = to_date(a.get("purchaseDate"))
    if years and not start:
        raise ApiError("Enter the purchase date: the warranty starts from it")
    a["warrantyYears"] = years
    a["warranty"] = add_years(start, years).isoformat() if years else ""


def add_product(db, body):
    pcat = "COMPONENT" if body.get("pcat") == "COMPONENT" else "ASSET"
    a = {k: s(body.get(k)) for k in PRODUCT_FIELDS}
    a["id"] = s(body.get("id")) or next_product_id(db, pcat)
    a["purchaseCost"] = num(body.get("purchaseCost"))
    a["invoiceFile"] = clean_file(body.get("invoiceFile"))
    a["photo"] = clean_photo(body.get("photo"))
    a["starOff"] = bool(body.get("starOff"))
    if not a["name"]:
        raise ApiError("Product name is required")
    if not a["category"]:
        raise ApiError("Select a product type")
    if not ID_RE.match(a["id"]):
        raise ApiError("Product ID: letters, numbers, dot, dash, slash or underscore (at most 30)")
    if any(x["id"].lower() == a["id"].lower() for x in db["assets"]):
        raise ApiError("That ID already exists")
    check_product(db, a, body)
    apply_warranty(a, body)
    want = "Component" if pcat == "COMPONENT" else "Asset"
    if a["category"] not in db["categories"]:
        db["categories"].append(a["category"])
        db["catTypes"][a["category"]] = want
    elif cat_type(db, a["category"]) != want:
        raise ApiError(a["category"] + " is not a " + want.lower() + " type")
    # A new product is never assigned: it waits in Inventory, Available (Working unless switched off).
    cond = "Not Working" if body.get("condition") == "Not Working" else "Working"
    a.update(location=STORE, status="Available", condition=cond, employee="", dept="", assignedDate="",
             addedBy=actor(), addedOn=today())
    db["assets"].append(a)
    db["movements"].append({"date": today(), "assetId": a["id"], "action": "Added to register",
                            "from": "—", "to": STORE, "notes": s(body.get("bulkNote"))})
    return "Product added successfully"


def add_products_bulk(db, body):
    """Add many identical products at once (e.g. 10 × RAM). Each gets its own ID; serials are optional, one per line."""
    try:
        qty = int(body.get("quantity") or 0)
    except (TypeError, ValueError):
        qty = 0
    if qty < 2 or qty > MAX_BULK:
        raise ApiError("Quantity must be between 2 and %d" % MAX_BULK)
    serials = [s(x) for x in (body.get("serials") or []) if s(x)]
    if len(serials) > qty:
        raise ApiError("More serial numbers (%d) than the quantity (%d)" % (len(serials), qty))
    if len({x.lower() for x in serials}) != len(serials):
        raise ApiError("Serial numbers must be different")
    pcat = "COMPONENT" if body.get("pcat") == "COMPONENT" else "ASSET"
    ids = []
    for i in range(qty):
        one = dict(body, id=next_product_id(db, pcat), serial=serials[i] if i < len(serials) else "",
                   bulkNote="Bulk add of %d" % qty)
        add_product(db, one)
        ids.append(one["id"])
    return "Added %d products (%s to %s)" % (qty, ids[0], ids[-1])


# ----------------------------------------------------------------- storage: cupboards > shelves > boxes > items
# db["storage"]: flat list of places {id, kind: cupboard|shelf|box, name, parent, location, notes}
# db["storeItems"]: what is kept there {id, place, name, quantity, remarks, productId, ...}
STORE_KINDS = {"cupboard": ("CB", None), "shelf": ("SH", "cupboard"), "box": ("BX", "shelf")}


def _place(db, pid, kind=None):
    for x in db["storage"]:
        if x["id"] == pid and (kind is None or x["kind"] == kind):
            return x
    raise ApiError("%s not found" % (kind or "Place").capitalize(), 404)


def _next_store_id(db, prefix, key="storage"):
    nums = [int(x["id"][len(prefix) + 1:]) for x in db[key] if re.match("^" + prefix + r"-\d+$", x.get("id", ""))]
    return "%s-%03d" % (prefix, max([0] + nums) + 1)


def place_path(db, pid):
    """(cupboard, shelf, box) records for a place id (missing levels are None)."""
    out = {"cupboard": None, "shelf": None, "box": None}
    x = next((y for y in db["storage"] if y["id"] == pid), None)
    while x:
        out[x["kind"]] = x
        x = next((y for y in db["storage"] if y["id"] == x.get("parent")), None)
    return out["cupboard"], out["shelf"], out["box"]


def place_label(db, pid):
    return " / ".join(x["name"] for x in place_path(db, pid) if x)


def storage_add(db, kind, body):
    if kind not in STORE_KINDS:
        raise ApiError("Unknown storage level")
    prefix, parent_kind = STORE_KINDS[kind]
    name = check_text(body.get("name"), kind.capitalize() + " name", 60, True)
    check_text(body.get("location"), "Location", 80)
    check_text(body.get("notes"), "Notes", 300)
    parent = ""
    if parent_kind:
        parent = _place(db, s(body.get("parent")), parent_kind)["id"]
    if any(x["kind"] == kind and x.get("parent", "") == parent and x["name"].lower() == name.lower() for x in db["storage"]):
        raise ApiError("%s '%s' already exists here" % (kind.capitalize(), name))
    rec = {"id": _next_store_id(db, prefix), "kind": kind, "name": name, "parent": parent,
           "location": s(body.get("location")) if kind == "cupboard" else "", "notes": s(body.get("notes")),
           "addedBy": actor(), "addedOn": today()}
    db["storage"].append(rec)
    return "%s '%s' added" % (kind.capitalize(), name)


def storage_rename(db, pid, body):
    x = _place(db, pid)
    name = check_text(body.get("name"), x["kind"].capitalize() + " name", 60, True)
    if any(y is not x and y["kind"] == x["kind"] and y.get("parent", "") == x.get("parent", "") and y["name"].lower() == name.lower()
           for y in db["storage"]):
        raise ApiError("%s '%s' already exists here" % (x["kind"].capitalize(), name))
    x["name"] = name
    if "notes" in body:
        x["notes"] = s(body.get("notes"))
    if x["kind"] == "cupboard" and "location" in body:
        x["location"] = s(body.get("location"))
    x["updatedBy"] = actor()
    return "%s renamed to '%s'" % (x["kind"].capitalize(), name)


def storage_delete(db, pid):
    x = _place(db, pid)
    ids, grow = {x["id"]}, True
    while grow:
        more = {y["id"] for y in db["storage"] if y.get("parent") in ids} - ids
        grow = bool(more)
        ids |= more
    n_items = sum(1 for it in db["storeItems"] if it.get("place") in ids)
    db["storage"] = [y for y in db["storage"] if y["id"] not in ids]
    db["storeItems"] = [it for it in db["storeItems"] if it.get("place") not in ids]
    return "%s '%s' deleted%s" % (x["kind"].capitalize(), x["name"], (" with %d item(s)" % n_items) if n_items else "")


def _item_fields(db, it, body):
    place = _place(db, s(body.get("place", it.get("place"))))
    if place["kind"] == "cupboard":
        raise ApiError("Choose a shelf (or a box on a shelf) for the item")
    pid = s(body.get("productId", it.get("productId", "")))
    if pid:
        prod = find_asset(db, pid)
        other = next((o for o in db["storeItems"] if o.get("productId") == pid and o.get("id") != it.get("id")), None)
        if other:
            raise ApiError("%s is already stored in %s" % (pid, place_label(db, other["place"])))
        if prod.get("status") == "Dead":
            raise ApiError("%s is in Dead stock" % pid)
    name = s(body.get("name", it.get("name"))) or (find_asset(db, pid)["name"] if pid else "")
    check_text(name, "Item name", 120, True)
    check_text(body.get("remarks"), "Remarks", 300)
    check_text(body.get("category"), "Type", 60)
    qty = s(body.get("quantity", it.get("quantity", "1")))
    if qty != s(it.get("quantity")) or "id" not in it:  # an old free-text quantity stays valid until it is changed
        if qty and not QTY_RE.match(qty):
            raise ApiError(QTY_HELP)
    cond = s(body.get("condition", it.get("condition", "")))
    if cond and cond != s(it.get("condition")) and cond not in ITEM_CONDITIONS:
        raise ApiError("Condition must be one of: " + ", ".join(ITEM_CONDITIONS))
    it.update(place=place["id"], name=name, productId=pid,
              quantity=s(body.get("quantity", it.get("quantity", "1"))) or ("1" if pid else ""),
              remarks=s(body.get("remarks", it.get("remarks", ""))),
              category=s(body.get("category", it.get("category", ""))),
              condition=s(body.get("condition", it.get("condition", ""))))
    return it


def store_item_add(db, body):
    if not s(body.get("quantity")) and not s(body.get("productId")):
        raise ApiError("Quantity is required")
    it = _item_fields(db, {"id": _next_store_id(db, "ITM", "storeItems")}, body)
    it.update(addedBy=actor(), addedOn=today())
    db["storeItems"].append(it)
    if it["productId"]:
        db["movements"].append({"date": today(), "assetId": it["productId"], "action": "Put in storage",
                                "from": "—", "to": place_label(db, it["place"]), "notes": ""})
    return "%s stored in %s" % (it["name"], place_label(db, it["place"]))


def store_item_update(db, iid, body):
    it = next((x for x in db["storeItems"] if x["id"] == iid), None)
    if not it:
        raise ApiError("Item not found", 404)
    old = it.get("place")
    _item_fields(db, it, body)
    it["updatedBy"] = actor()
    if it["productId"] and old != it["place"]:
        db["movements"].append({"date": today(), "assetId": it["productId"], "action": "Moved in storage",
                                "from": place_label(db, old), "to": place_label(db, it["place"]), "notes": ""})
    return "%s updated" % it["name"]


def store_item_delete(db, iid):
    it = next((x for x in db["storeItems"] if x["id"] == iid), None)
    if not it:
        raise ApiError("Item not found", 404)
    db["storeItems"].remove(it)
    return "%s removed from %s" % (it["name"], place_label(db, it["place"]))


def storage_rows(db, cupboard_id=None):
    """Rows for the storage report, in cupboard > shelf > box order (items directly on a shelf first)."""
    assets = {a["id"]: a for a in db["assets"]}
    kids = lambda pid, kind: [x for x in db["storage"] if x.get("parent") == pid and x["kind"] == kind]
    rows = []

    def item_row(cb, sh, bx, it):
        a = assets.get(it.get("productId")) or {}
        return [cb["name"], cb.get("location", ""), sh["name"], bx["name"] if bx else "", it["name"], it.get("quantity", ""),
                it.get("remarks", ""), it.get("productId", ""), it.get("category") or a.get("category", ""),
                " ".join(v for v in [a.get("brand", ""), a.get("model", "")] if v), a.get("serial", ""),
                it.get("condition") or a.get("condition", ""), a.get("status", ""), it.get("addedBy", ""), it.get("addedOn", "")]
    for cb in [x for x in db["storage"] if x["kind"] == "cupboard" and (not cupboard_id or x["id"] == cupboard_id)]:
        for sh in kids(cb["id"], "shelf"):
            for it in [i for i in db["storeItems"] if i.get("place") == sh["id"]]:
                rows.append(item_row(cb, sh, None, it))
            for bx in kids(sh["id"], "box"):
                items = [i for i in db["storeItems"] if i.get("place") == bx["id"]]
                for it in items:
                    rows.append(item_row(cb, sh, bx, it))
    return rows


STORAGE_COLS = [("cupboard", "Cupboard"), ("cbLocation", "Cupboard location"), ("shelf", "Shelf"), ("box", "Box"),
                ("name", "Name"), ("quantity", "Quantity"), ("remarks", "Remarks"), ("productId", "Product ID"),
                ("category", "Product type"), ("brandModel", "Brand / model"), ("serial", "Serial number"),
                ("condition", "Condition"), ("status", "Status"), ("addedBy", "Added by"), ("addedOn", "Added on")]


def storage_xlsx(db, qs):
    """Storage report workbook: one sheet per cupboard laid out like the paper register
    (shelf written once, then its items), plus an "All cupboards" sheet."""
    g = lambda k: (qs.get(k) or [""])[0]
    cols = [col(k, l, "date" if k == "addedOn" else "text") for k, l in STORAGE_COLS]
    sheets = []
    full = filter_report({"name": "storage", "title": "All cupboards", "columns": cols, "rows": storage_rows(db)}, qs)
    for cb in [x for x in db["storage"] if x["kind"] == "cupboard"]:
        rows = [r_ for r_ in full["rows"] if r_[0] == cb["name"]]
        filtered = any(g(k) for k in ("q", "df", "dt")) or any(k.startswith("f_") and g(k) for k in qs)
        if (g("cupboard") and g("cupboard") != cb["id"]) or (filtered and not rows):
            continue
        out, last = [], None
        for r_ in rows:
            out.append([r_[2] if r_[2] != last else ""] + r_[3:])
            last = r_[2]
        sheets.append({"title": cb["name"], "columns": cols[2:], "rows": out})
    sheets.append(dict(full, title="All cupboards"))
    return "assetdesk-storage-%s.xlsx" % today(), xlsx_bytes(sheets)


# ----------------------------------------------------------------- daily activity entry
ACTIVITIES = ["Class", "Seminar / Work Shop", "Marketing Support", "Course Preparation", "Self Learning / Knowledge Sharing",
              "Faculty Development", "Travelling Time", "Others", "Complaints", "Raise Complaint", "Troubleshooting",
              "Tech Support", "Repair", "Lab Maintenance", "Exam Admit", "VPN Assign"]
# "Create Complaint" is its own page now (Complaints). Entries saved in the old tab stay in the lists and reports.
OLD_ACTIVITIES = ["Create Complaint"]
NOT_PERFORMANCE = ("Others", "Raise Complaint")  # time that is not counted as activity performance
PLACES = ["Center", "College", "Corporate", "Work from home"]
DAY_START = "09:00"
DEFAULT_DROPDOWNS = {  # admin edits these in Settings > Dropdown values
    "colleges": ["Head Office", "Partner College 1"],
    "depts": ["CSE", "IT", "ECE", "EEE", "MECH", "MBA", "MCA"],
    "sections": ["A", "B", "C", "D"],
    "yop": ["2025", "2026", "2027", "2028"],
    "courses": ["Python", "Java", "Networking (CCNA)", "Web Development", "Data Science"],
    "sessionTypes": ["Theory", "Lab / Practical", "Assessment", "Project"],
    "materialTypes": ["PPT", "Notes / PDF", "Lab manual", "Question bank", "Video"],
    "fdTypes": ["Team meeting", "Training attended", "Review meeting", "Break"],
    "travelModes": ["Bike", "Car", "Bus", "Train", "Auto / Cab", "Walk"],
    "othersHeadings": ["Lab maintenance", "System installation", "Inventory work", "Admin work", "Other"],
    "issueNames": ["System not working", "Network / Internet", "Power / UPS", "Projector / Display", "Software licence", "Other"],
    "complaintLocations": ["Corporate", "Center", "College"],
    "techPlaces": [],
    "travelPurposes": ["Buy new", "Replace", "Resale", "Check product info"],
    "examTypes": ["Pearson", "Red Hat", "PSI"],
}
OPEN_DROPDOWNS = ("complaintLocations", "techPlaces", "travelPurposes", "examTypes")  # every login may add a value to these from Daily Entry
ACTIVITY_REQUIRED = {  # field: label, per activity
    "Class": {"college": "College name", "dept": "Dept", "course": "Course", "topic": "Topic covered"},
    "Seminar / Work Shop": {"semType": "Type", "college": "College name", "dept": "Dept"},
    "Marketing Support": {"mktType": "Marketing type", "college": "College name / Database name", "totalCalls": "Total calls"},
    "Course Preparation": {"course": "Course ID", "details": "Session details"},
    "Self Learning / Knowledge Sharing": {"slType": "Type", "course": "Course ID", "details": "Session details"},
    "Faculty Development": {"fdType": "Type", "remarks": "Remarks"},
    "Travelling Time": {"fromPlace": "From place", "toPlace": "To place", "mode": "Mode of travel", "purpose": "Purpose"},
    "Others": {"heading": "Heading"},
    "Complaints": {"complaintId": "Complaint", "sortStatus": "Status", "sortDate": "Sort out date"},
    "Raise Complaint": {"raiseLocation": "Raise complaint location", "issueName": "Issue name"},
    "Troubleshooting": {"compFrom": "Component from", "compName": "Component name", "workDone": "Troubleshoot work"},
    "Tech Support": {"techPlace": "Tech support place", "productBought": "Product bought", "buyQty": "Quantity"},
    "Repair": {"prodLocation": "Product location", "product": "Product name", "repairedBy": "How repaired"},
    "Lab Maintenance": {"maintPlace": "Maintenance place", "maintProducts": "Products", "maintWork": "Work done"},
    "Exam Admit": {"examType": "Exam type"},
    "VPN Assign": {"vpnPlace": "Assigned at", "students": "No. of students", "courseName": "Course name"},
}
FIELD_MAX = {"workDone": ("Troubleshoot work", 1000), "maintProducts": ("Products", 3000)}  # every other field: at most 500 characters


ENTRY_NUMBERS = {"students": "Total students", "totalCalls": "Total calls", "quantity": "Activity quantity", "gradeA": "Grade A",
                 "gradeBplus": "Grade B+", "gradeBminus": "Grade B-", "gradeC": "Grade C", "gradeNR": "Grade NR"}


def _mins(t):
    m = re.match(r"^(\d{1,2}):(\d{2})$", s(t))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _who(body):
    """Whose entries: staff always themselves; an admin may pick another login."""
    u = s(body.get("user")) or ACTOR.get("username", "")
    if u != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only enter your own activities", 403)
    found = next((x for x in load_users() if x["username"] == u), None)
    if not found:
        raise ApiError("Unknown user")
    return found


def day_status(db, user, d):
    return next((x for x in db["dayStatus"] if x["user"] == user and x["date"] == d), None)


def _check_entry(db, e, ignore_id=None):
    if e["activity"] not in ACTIVITIES:
        raise ApiError("Choose an activity")
    if not to_date(e["date"]):
        raise ApiError("Choose the activity date")
    if e["date"] > today():
        raise ApiError("You cannot enter activities for a future date")
    a, b = _mins(e["timeFrom"]), _mins(e["timeTo"])
    if a is None:
        raise ApiError("Enter Time From as HH:MM")
    if b is None:
        raise ApiError("Enter Time To as HH:MM")
    if b <= a:
        raise ApiError("Time To must be after Time From")
    if e["place"] not in PLACES:
        raise ApiError("Choose where you worked (Center, College, Corporate or Work from home)")
    st = day_status(db, e["user"], e["date"])
    if st and st.get("declare") in ("Leave", "Week off"):
        raise ApiError("%s is declared as %s. Change Declare to None first." % (e["date"], st["declare"]))
    for k, label in ACTIVITY_REQUIRED[e["activity"]].items():
        if not s(e["fields"].get(k)):
            raise ApiError("%s is required" % label)
    who = s(e["fields"].get("faculty"))
    if who and not any(p["name"] == who and not p.get("old") for p in db["people"]):
        before = next((x for x in db["dailyEntries"] if x["id"] == ignore_id), None) if ignore_id else None
        if not before or before["fields"].get("faculty") != who:  # somebody who has left stays in the entries made before
            raise ApiError("Choose the faculty name from the list")
    for k, label in ENTRY_NUMBERS.items():
        if s(e["fields"].get(k)):
            check_whole(e["fields"][k], label, 0, 99999)
    if e["activity"] == "VPN Assign":
        check_whole(e["fields"].get("students"), "No. of students", 1, 99999)
        if e["fields"]["vpnPlace"] not in ("Center", "College"):
            raise ApiError("Choose Center or College")
        if e["fields"]["vpnPlace"] == "College" and not s(e["fields"].get("college")):
            raise ApiError("College name is required")
        if e["fields"]["vpnPlace"] == "Center":
            e["fields"].pop("college", None)
    if e["activity"] == "Lab Maintenance" and e["fields"]["maintWork"] not in ("Replace", "Cleaning"):
        raise ApiError("Work done must be Replace or Cleaning")
    if e["activity"] == "Complaints":
        _fill_complaint(db, e)
    if e["activity"] == "Tech Support":
        check_whole(e["fields"].get("buyQty"), "Quantity", 1, 99999)
    for k, v in e["fields"].items():
        check_text(v, *FIELD_MAX.get(k, ("Text", 500)))
    if e["activity"] == "Marketing Support":
        graded = sum(int(s(e["fields"].get(k)) or 0) for k in ENTRY_NUMBERS if k.startswith("grade"))
        if graded > int(s(e["fields"].get("totalCalls")) or 0):
            raise ApiError("The call grades add up to %d, more than Total calls" % graded)
    if e["activity"] == "Travelling Time" and e["fields"].get("fromPlace") == e["fields"].get("toPlace"):
        raise ApiError("From place and To place must be different")
    if e.get("issue") == "Yes" and not s(e.get("issueText")):
        raise ApiError("Describe the issue you faced")
    for o in db["dailyEntries"]:
        if o["user"] == e["user"] and o["date"] == e["date"] and o["id"] != ignore_id:
            oa, ob = _mins(o["timeFrom"]), _mins(o["timeTo"])
            if a < ob and oa < b:
                raise ApiError("%s-%s overlaps your %s entry (%s-%s)" % (e["timeFrom"], e["timeTo"], o["activity"], o["timeFrom"], o["timeTo"]))
    e["minutes"] = b - a


def _entry_from(body, user):
    f = body.get("fields") if isinstance(body.get("fields"), dict) else {}
    return {"user": user["username"], "userName": user["name"], "date": s(body.get("date"))[:10], "activity": s(body.get("activity")),
            "timeFrom": s(body.get("timeFrom")).zfill(5), "timeTo": s(body.get("timeTo")).zfill(5), "place": s(body.get("place")) or "Center",
            "fields": {k: (s(v) if not isinstance(v, (int, float)) else v) for k, v in f.items() if k and len(k) < 40},
            "issue": "Yes" if body.get("issue") == "Yes" else "No", "issueText": s(body.get("issueText"))[:500]}


def _fill_complaint(db, e):
    """Who complained, the type and the date always come from the complaint itself, not from the form."""
    f = e["fields"]
    c = find_complaint(db, f["complaintId"])
    if f["sortStatus"] not in COMPLAINT_STATUSES:
        raise ApiError("Choose the status: " + ", ".join(COMPLAINT_STATUSES))
    check_date(f["sortDate"], "Sort out date", True, future=f["sortStatus"] != "Solved")
    if f["sortDate"] < c["date"]:
        raise ApiError("Sort out date cannot be before the complaint date (%s)" % c["date"])
    f.update(complaintBy=c["employee"], complaintType=c["type"], complaintDate=c["date"])


EXAM_LINK = ("examRecord", "examFile", "examCount")


def _entry_effects(db, e, body):
    """What saving an entry does elsewhere: the complaint gets its new status, a students file goes to Exam Students."""
    if e["activity"] == "Complaints":
        f = e["fields"]
        set_complaint_status(find_complaint(db, f["complaintId"]), f["sortStatus"], f["sortDate"], f.get("remarks"))
    if e["activity"] == "Exam Admit" and body.get("examFile"):
        r_ = exam_add({"examDate": e["date"], "examType": e["fields"]["examType"], "file": body["examFile"]}, reuse=True)
        e["fields"].update(examRecord=r_["id"], examFile=r_["name"], examCount=r_["count"])


def daily_solve(db, eid):
    """Takes an issue off the pending list. Any login may do it: whoever fixed it is not always who reported it."""
    o = next((x for x in db["dailyEntries"] if x["id"] == eid), None)
    if not o:
        raise ApiError("Entry not found", 404)
    o.update(issueSolvedBy=actor(), issueSolvedOn=today())
    return "Issue marked solved"


# ---- lab support entries are also rows of the Daily Entry app (collection "daily_entries"), so its reports and its auto-inactive job
# count them. AssetDesk only ever changes or deletes rows that it made itself: "source" is "assetdesk" and "id" starts with ADK-.
DAILY_ROWS = "daily_entries"
DAILY_TYPES = {"Class": "class", "Seminar / Work Shop": "seminar", "Marketing Support": "marketing", "Course Preparation": "learning",
               "Self Learning / Knowledge Sharing": "selfLearning", "Faculty Development": "facultyDevelopment", "Travelling Time": "travelling",
               "Others": "others", "Raise Complaint": "complaint", "Create Complaint": "complaint",  # the app's own types; below: new ones
               "Complaints": "complaints", "Troubleshooting": "troubleshooting", "Tech Support": "techSupport", "Repair": "repair",
               "Lab Maintenance": "labMaintenance", "Exam Admit": "examAdmit", "VPN Assign": "vpnAssign"}
_UNDO = []  # takes back the row if AssetDesk's own save fails right after it


def _daily_rows():
    return _emp_db()[DAILY_ROWS]


def _mirrored(e, user):
    return USE_MONGO and bool(e.get("dailyId") or user.get("lab"))


def _daily_try(work):
    try:
        return work()
    except ApiError:
        raise
    except Exception as x:
        if type(x).__name__ == "DuplicateKeyError":
            raise ApiError("The Daily Entry app already has an entry of this person that starts at this time. Nothing was saved.")
        sys.stderr.write("Daily Entry rows: %s\n" % str(x)[:300])
        raise ApiError("Nothing was saved, because the entry could not be written to the Daily Entry database. " + _emp_problem(x), 503)


def mirror_check(e, user):
    """Before anything is saved: the person needs a code there, and the time must still be free in the Daily Entry app."""
    if not _mirrored(e, user) or not user.get("lab"):
        return
    if not user.get("code"):
        raise ApiError("%s has no code in the Daily Entry app, so the entry cannot be saved there" % user["name"])
    for r_ in _daily_try(lambda: list(_daily_rows().find({"facultyCode": user["code"], "activityDate": e["date"]}, {"id": 1, "timeFrom": 1, "timeTo": 1}).limit(200))):
        a, b = _mins(r_.get("timeFrom")), _mins(r_.get("timeTo"))
        if r_.get("id") != e.get("dailyId") and a is not None and b is not None and _mins(e["timeFrom"]) < b and a < _mins(e["timeTo"]):
            raise ApiError("The Daily Entry app already has an entry of %s from %s to %s on this day" % (user["name"], r_["timeFrom"], r_["timeTo"]))


def mirror_save(e, user):
    if not _mirrored(e, user):
        return
    details = {k: s(v) for k, v in e["fields"].items() if k != "examRecord"}
    details.update(issueFaced="Yes" if e["issue"] == "Yes" else "", issueType="", issueDetails=e["issueText"] if e["issue"] == "Yes" else "")
    now = datetime.now(timezone.utc).isoformat()
    row = {"activityDate": e["date"], "facultyIn": e["place"], "timeFrom": e["timeFrom"], "timeTo": e["timeTo"], "activityType": DAILY_TYPES[e["activity"]],
           "details": details, "updatedAt": now, "searchText": " ".join(v for k, v in details.items() if v and k != "issueFaced")}
    if user.get("lab"):
        row.update(facultyCode=user["code"], facultyName=user["name"])

    def work():
        rows = _daily_rows()
        if e.get("dailyId"):
            mine = {"id": e["dailyId"], "source": "assetdesk"}
            before = rows.find_one_and_update(mine, {"$set": row})
            if before:
                _UNDO.append(lambda: rows.replace_one({"_id": before["_id"]}, before))
                return
        if not user.get("lab"):
            return  # deleted there, and the person is no longer lab support
        counter = mongo()["settings"]
        while True:  # a number of its own, so it can never be one of the app's DAE- numbers
            counter.update_one({"_id": "dailyRows"}, {"$inc": {"n": 1}}, upsert=True)
            new = "ADK-%d" % counter.find_one({"_id": "dailyRows"})["n"]
            if not rows.find_one({"id": new}, {"_id": 1}):
                break
        at = rows.insert_one(dict(row, id=new, outstation=None, createdBy=actor(), createdAt=now, source="assetdesk")).inserted_id
        _UNDO.append(lambda: rows.delete_one({"_id": at}))
        e["dailyId"] = new
    _daily_try(work)


def mirror_delete(e):
    if USE_MONGO and e.get("dailyId"):
        def work():
            rows = _daily_rows()
            gone = rows.find_one_and_delete({"id": e["dailyId"], "source": "assetdesk"})
            if gone:
                _UNDO.append(lambda: rows.insert_one(gone))
        _daily_try(work)


def daily_add(db, body):
    user = _who(body)
    e = _entry_from(body, user)
    for k in EXAM_LINK:
        e["fields"].pop(k, None)
    e["id"] = _next_store_id(db, "DAY", "dailyEntries")
    _check_entry(db, e)
    mirror_check(e, user)
    _entry_effects(db, e, body)
    mirror_save(e, user)
    e.update(addedBy=actor(), addedOn=today())
    db["dailyEntries"].append(e)
    return "%s %s-%s saved" % (e["activity"], e["timeFrom"], e["timeTo"])


def daily_update(db, eid, body):
    o = next((x for x in db["dailyEntries"] if x["id"] == eid), None)
    if not o:
        raise ApiError("Entry not found", 404)
    if o["user"] != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only change your own entries", 403)
    user = next((x for x in load_users() if x["username"] == o["user"]), {"username": o["user"], "name": o.get("userName", "")})
    e = _entry_from(dict(body, date=o["date"]), user)
    e["id"] = eid
    for k in EXAM_LINK:
        e["fields"].pop(k, None)
        if e["activity"] == o["activity"] and k in o["fields"]:
            e["fields"][k] = o["fields"][k]
    _check_entry(db, e, ignore_id=eid)
    if o.get("dailyId"):
        e["dailyId"] = o["dailyId"]
    mirror_check(e, user)
    _entry_effects(db, e, body)
    mirror_save(e, user)
    if (e["issue"], e["issueText"]) != (o.get("issue"), o.get("issueText")):  # a new issue is pending again
        o.pop("issueSolvedBy", None)
        o.pop("issueSolvedOn", None)
    o.update(e, updatedBy=actor(), updatedOn=today())
    return "%s %s-%s updated" % (e["activity"], e["timeFrom"], e["timeTo"])


def daily_delete(db, eid):
    o = next((x for x in db["dailyEntries"] if x["id"] == eid), None)
    if not o:
        raise ApiError("Entry not found", 404)
    if o["user"] != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only delete your own entries", 403)
    mirror_delete(o)
    db["dailyEntries"].remove(o)
    return "%s %s-%s deleted" % (o["activity"], o["timeFrom"], o["timeTo"])


def daily_declare(db, body):
    user = _who(body)
    d, dec = s(body.get("date"))[:10], s(body.get("declare"))
    if not to_date(d):
        raise ApiError("Choose the date")
    if dec not in ("", "None", "Leave", "Week off"):
        raise ApiError("Declare must be None, Leave or Week off")
    db["dayStatus"] = [x for x in db["dayStatus"] if not (x["user"] == user["username"] and x["date"] == d)]
    if dec in ("Leave", "Week off"):
        if any(x["user"] == user["username"] and x["date"] == d for x in db["dailyEntries"]):
            raise ApiError("Delete the entries of %s before declaring %s" % (d, dec))
        db["dayStatus"].append({"user": user["username"], "userName": user["name"], "date": d, "declare": dec, "by": actor()})
        return "%s declared as %s" % (d, dec)
    return "%s is a working day" % d


def set_dropdown(db, key, body):
    if key not in DEFAULT_DROPDOWNS:
        raise ApiError("Unknown list", 404)
    vals = [check_text(v, "Each value", 80) for v in (body.get("values") or []) if s(v)]
    if not vals:
        raise ApiError("Enter at least one value")
    db["dropdowns"][key] = list(dict.fromkeys(vals))
    return "List saved (%d values)" % len(db["dropdowns"][key])


def add_dropdown_value(db, key, body):
    """One new value from the Daily Entry page (the + button or Ctrl+A). Removing values stays with the admin."""
    if key not in OPEN_DROPDOWNS:
        raise ApiError("Values cannot be added to this list here", 403)
    v = check_text(body.get("value"), "New value", 80, True)
    vals = db["dropdowns"][key]
    if any(x.lower() == v.lower() for x in vals):
        return "%s is already in the list" % v
    if len(vals) >= 500:
        raise ApiError("This list is full (500 values)")
    vals.append(v)
    return "%s added to the list" % v


def entry_details(e):
    f = e.get("fields", {})
    order = ["faculty", "vpnPlace", "college", "dept", "section", "yop", "course", "session", "topic", "students", "courseName",
             "complaintId", "complaintBy", "complaintDate", "sortStatus", "sortDate", "maintPlace", "maintWork", "maintProducts", "semType", "role", "mktType", "totalCalls",
             "fresh", "gradeA", "gradeBplus", "gradeBminus", "gradeC", "gradeNR", "database", "slType", "sessionType", "materialType",
             "quantity", "stored", "details", "fdType", "fromPlace", "toPlace", "mode", "purpose", "heading",
             "raisedBy", "complaint", "complaintType", "complaintLocation", "raiseLocation", "issueName", "prodLocation", "prodType", "product",
             "solution", "issueRemarks", "compFrom", "compName", "workDone", "techPlace", "productBought", "buyQty", "techAddress",
             "repairedBy", "examType", "examFile", "examCount", "remarks"]
    names = {"semType": "type", "mktType": "type", "slType": "type", "fdType": "type", "gradeA": "A", "gradeBplus": "B+",
             "gradeBminus": "B-", "gradeC": "C", "gradeNR": "NR", "totalCalls": "calls", "stored": "stored at",
             "raisedBy": "raised by", "complaintType": "type", "complaintLocation": "location", "raiseLocation": "location",
             "issueName": "issue", "issueRemarks": "remarks", "prodLocation": "product location", "prodType": "product type",
             "compFrom": "from", "compName": "component", "workDone": "work done", "techPlace": "place", "productBought": "bought",
             "buyQty": "quantity", "techAddress": "address", "repairedBy": "repaired", "examType": "exam",
             "vpnPlace": "at", "courseName": "course", "complaintId": "complaint", "complaintBy": "given by", "complaintDate": "given on",
             "sortStatus": "status", "sortDate": "sort out date", "maintPlace": "place", "maintWork": "work", "maintProducts": "products",
             "examFile": "students file", "examCount": "students"}
    parts = [("%s: %s" % (names.get(k, k), f[k])) for k in order if s(f.get(k))]
    return "; ".join(parts)


# ----------------------------------------------------------------- complaints (their own page; worked on from Daily Entry > Complaints)
COMPLAINT_STATUSES = ["Pending", "In progress", "Solved"]
COMPLAINT_BY = ["Faculty", "MIS", "Admin", "HR", "Counsellor"]
COMPLAINT_TYPES = ["Components", "Devices", "Inventory changes"]


def find_complaint(db, cid):
    c = next((x for x in db["complaints"] if x["id"] == cid), None)
    if not c:
        raise ApiError("Complaint not found", 404)
    return c


def _complaint_from(db, body, old=None):
    name = check_text(body.get("employee"), "Employee name", 80, True)
    p = find_person(db, name=name)
    if not p and (not old or old["employee"] != name):
        raise ApiError("Choose the employee from the list")
    c = {"raisedBy": s(body.get("raisedBy")), "employee": name, "location": s(body.get("location")), "type": s(body.get("type")),
         "details": check_text(body.get("details"), "Complaint details", 2000, True)}
    if c["raisedBy"] not in COMPLAINT_BY:
        raise ApiError("Raised by is required")
    if c["location"] not in ("Center", "College"):
        raise ApiError("Choose the complaint location: Center or College")
    if c["type"] not in COMPLAINT_TYPES:
        raise ApiError("Choose the type of complaint")
    if c["details"].endswith("Complaint:"):
        raise ApiError("Write what the complaint is after the employee details")
    if p:
        c.update(empId=p["id"], dept=p.get("dept", ""))
    return c


def complaint_add(db, body):
    c = _complaint_from(db, body)
    c.update(id=_next_store_id(db, "COM", "complaints"), date=check_date(body.get("date") or today(), "Complaint date", True), status="Pending",
             sortDate="", solvedBy="", note="", by=actor(), byUser=ACTOR.get("username", ""), createdOn=today())
    db["complaints"].append(c)
    return "Complaint %s created" % c["id"]


def complaint_update(db, cid, body):
    c = find_complaint(db, cid)
    if c.get("byUser") != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("Only the person who created it or an admin can edit a complaint", 403)
    c.update(_complaint_from(db, body, c), date=check_date(body.get("date") or c["date"], "Complaint date", True), updatedBy=actor(), updatedOn=today())
    return "Complaint %s updated" % cid


def set_complaint_status(c, status, day, note):
    c.update(status=status, sortDate=day or "", note=s(note) or c.get("note", ""), solvedBy=actor() if status == "Solved" else "",
             statusBy=actor(), statusOn=today())


# ----------------------------------------------------------------- exam students (their own collection, never sent with the page data)
EXAM_TYPES = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
              ".csv": "text/csv; charset=utf-8"}
EXAM_DIR = os.path.join(DATA_DIR, "exams")
EXAM_MANUAL = ["Student name", "Register no.", "Phone", "Email", "College", "Exam / course", "Exam time"]
MAX_STUDENTS, MAX_COLUMNS = 5000, 60


def exam_table(name, raw):
    """(columns, rows) of a students sheet. Any column names are fine; title lines above the header row are skipped."""
    ext = os.path.splitext(name.lower())[1]
    if ext in (".xlsx", ".xlsm"):
        rows = [r_ for _, r_ in read_xlsx_rows(raw, dates=True)]
    elif ext == ".csv":
        import csv
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    else:
        raise ApiError("Upload an Excel file (.xlsx) or .csv. Old .xls files: open in Excel and Save As .xlsx")
    rows = [[v if isinstance(v, (int, float)) and not isinstance(v, bool) else s(v)[:500] for v in r_] for r_ in rows]
    rows = [r_ for r_ in rows if any(s(v) for v in r_)]
    filled = lambda r_: sum(1 for v in r_ if s(v))
    if len(rows) < 2:
        raise ApiError("The file needs a row of column names and at least one student")
    need = max(filled(r_) for r_ in rows[:20]) * 0.6
    at = next(i for i, r_ in enumerate(rows[:20]) if filled(r_) >= need)
    head, rows = rows[at], rows[at + 1:]
    if not rows:
        raise ApiError("No students found under the column names")
    wide = max([len(head)] + [len(r_) for r_ in rows])
    if wide > MAX_COLUMNS or len(rows) > MAX_STUDENTS:
        raise ApiError("At most %d students and %d columns per file" % (MAX_STUDENTS, MAX_COLUMNS))
    grid = [r_ + [""] * (wide - len(r_)) for r_ in rows]
    cols, used = [], [i for i in range(wide) if (i < len(head) and s(head[i])) or any(s(r_[i]) for r_ in grid)]
    for i in used:
        base = label = (s(head[i])[:80] if i < len(head) else "") or "Column %d" % (i + 1)
        n = 2
        while label in cols:
            label, n = "%s (%d)" % (base, n), n + 1
        cols.append(label)
    return cols, [[r_[i] for i in used] for r_ in grid]


def exam_list():
    """Every record without its students, newest exam first."""
    if USE_MONGO:
        recs = list(mongo()["exam_records"].find({}, {"_id": 0, "data": 0, "rows": 0}))
    else:
        recs = [{k: v for k, v in exam_get(f[:-5]).items() if k not in ("data", "rows")} for f in (os.listdir(EXAM_DIR) if os.path.isdir(EXAM_DIR) else []) if f.endswith(".json")]
    return sorted(recs, key=lambda r_: (r_["examDate"], r_["uploadedAt"]), reverse=True)


def exam_get(rid):
    rec = None
    if re.match(r"^EX-[0-9a-f]{16}$", rid or ""):
        if USE_MONGO:
            rec = mongo()["exam_records"].find_one({"_id": rid}, {"_id": 0})
        elif os.path.isfile(os.path.join(EXAM_DIR, rid + ".json")):
            with open(os.path.join(EXAM_DIR, rid + ".json"), encoding="utf-8") as f:
                rec = json.load(f)
            rec["data"] = base64.b64decode(rec["data"])
    if not rec:
        raise ApiError("Exam record not found", 404)
    return rec


def exam_add(body, reuse=False):
    """Save one students list: an uploaded file, or students typed on the page. reuse: the same file again gives the saved record."""
    day = check_date(body.get("examDate"), "Exam date", True)
    typ = check_text(body.get("examType"), "Exam type", 80, True)
    if isinstance(body.get("file"), dict):
        name = re.sub(r'[\x00-\x1f"\\/:*?<>|]', "_", os.path.basename(s(body["file"].get("name"))))[-120:] or "students.xlsx"
        try:
            raw = base64.b64decode(s(body["file"].get("data")).split(",")[-1], validate=True)
        except (ValueError, TypeError):
            raise ApiError("Could not read the file")
        if not raw:
            raise ApiError("The file is empty")
        if len(raw) > MAX_UPLOAD:
            raise ApiError("File is larger than %d MB" % (MAX_UPLOAD // (1024 * 1024)))
        try:
            cols, rows = exam_table(name, raw)
        except ApiError:
            raise
        except Exception:  # damaged or password-protected workbook: any part of it can fail to parse
            raise ApiError("The file could not be read. Open it in Excel, save it again as .xlsx and retry.")
        source = "File"
    else:
        given = body.get("students") if isinstance(body.get("students"), list) else []
        rows = [[check_text(v, EXAM_MANUAL[i], 120) for i, v in enumerate((list(r_) + [""] * len(EXAM_MANUAL))[:len(EXAM_MANUAL)])] for r_ in given if isinstance(r_, list)]
        rows = [r_ for r_ in rows if any(r_)]
        if not rows:
            raise ApiError("Enter at least one student, or choose an Excel file")
        if len(rows) > MAX_STUDENTS:
            raise ApiError("At most %d students per list" % MAX_STUDENTS)
        if any(not r_[0] for r_ in rows):
            raise ApiError("Student name is required on every row")
        cols, source = EXAM_MANUAL, "Typed"
        name = re.sub(r"[^A-Za-z0-9]+", "-", typ).strip("-") + "-students-" + day + ".xlsx"
        raw = xlsx_bytes([{"title": "Students", "columns": [col(str(i), c) for i, c in enumerate(cols)], "rows": rows}])
    # typed lists are compared by their rows: the made-up .xlsx differs every time
    mark = hashlib.sha256(raw if source == "File" else json.dumps(rows).encode("utf-8")).hexdigest()
    same = next((r_ for r_ in exam_list() if r_["hash"] == mark and r_["examDate"] == day and r_["examType"] == typ), None)
    if same:
        if reuse:
            return same
        raise ApiError("This list is already saved for %s (%s), uploaded by %s" % (day, typ, same["uploadedBy"]))
    rec = {"id": "EX-" + secrets.token_hex(8), "examDate": day, "examType": typ, "name": name, "source": source, "columns": cols, "rows": rows,
           "count": len(rows), "size": len(raw), "hash": mark, "uploadedBy": actor(), "uploadedByUser": ACTOR.get("username", ""),
           "uploadedOn": today(), "uploadedAt": int(time.time())}
    if USE_MONGO:
        from bson.binary import Binary
        mongo()["exam_records"].insert_one(dict(rec, _id=rec["id"], data=Binary(raw)))
    else:
        os.makedirs(EXAM_DIR, exist_ok=True)
        with open(os.path.join(EXAM_DIR, rec["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(dict(rec, data=base64.b64encode(raw).decode("ascii")), f, ensure_ascii=False)
    return rec


def exam_change(method, p, body):
    if method == "POST" and p == ["exams"]:
        r_ = exam_add(body)
        return {"message": "%d student%s saved" % (r_["count"], "" if r_["count"] == 1 else "s"), "records": exam_list()}
    if method == "DELETE" and len(p) == 2:
        if ACTOR["role"] != "admin":
            raise ApiError("Only an admin can delete exam records", 403)
        exam_get(p[1])
        if USE_MONGO:
            mongo()["exam_records"].delete_one({"_id": p[1]})
        else:
            os.remove(os.path.join(EXAM_DIR, p[1] + ".json"))
        return {"message": "Exam record deleted", "records": exam_list()}
    raise ApiError("Not found", 404)


def exam_export(qs):
    """All students of the records that match the page filters, in one sheet."""
    g = lambda k: (qs.get(k) or [""])[0]
    recs = [r_ for r_ in exam_list() if (not g("year") or r_["examDate"][:4] == g("year")) and (not g("month") or r_["examDate"][5:7] == g("month"))
            and (not g("date") or r_["examDate"] == g("date")) and (not g("type") or r_["examType"] == g("type")) and (not g("by") or r_["uploadedBy"] == g("by"))]
    if not recs:
        raise ApiError("No exam records match these filters")
    heads, rows = [], []
    for c in (c for r_ in recs for c in r_["columns"]):
        if c not in heads:
            heads.append(c)
    for r_ in recs:
        full = exam_get(r_["id"])
        for st in full["rows"]:
            one = dict(zip(full["columns"], st))
            rows.append([r_["examDate"], r_["examType"], r_["uploadedBy"], r_["name"]] + [one.get(h, "") for h in heads])
    cols = [col("d", "Exam date"), col("t", "Exam type"), col("b", "Uploaded by"), col("f", "File")] + [col(str(i), h) for i, h in enumerate(heads)]
    return "exam-students-%s.xlsx" % (g("date") or "-".join(x for x in (g("year"), g("month")) if x) or "all"), xlsx_bytes([{"title": "Students", "columns": cols, "rows": rows}])


# ----------------------------------------------------------------- monthly report (staff: their own; admin: everyone)

def monthly(db, qs):
    import calendar
    month = (qs.get("month") or [""])[0] or today()[:7]
    if not re.match(r"^20\d{2}-(0[1-9]|1[0-2])$", month):
        raise ApiError("Choose a month")
    admin = ACTOR["role"] == "admin"
    admin = admin and not ACTOR.get("lab")  # lab support see their own month only
    want = (qs.get("user") or [""])[0] if admin else ACTOR["username"]
    ents = [e for e in db["dailyEntries"] if e["date"][:7] == month]
    marks = [x for x in db["dayStatus"] if x["date"][:7] == month]
    people = {u["username"]: u["name"] for u in load_users()}
    for x in ents + marks:  # a login that was deleted later still counts in its old months
        people.setdefault(x["user"], x.get("userName") or x["user"])
    days = calendar.monthrange(int(month[:4]), int(month[5:]))[1]
    acts = ACTIVITIES + [a for a in OLD_ACTIVITIES if any(e["activity"] == a for e in ents)]
    out = []
    for u, name in people.items():
        if want and u != want:
            continue
        mine, st = [e for e in ents if e["user"] == u], {int(x["date"][8:]): x["declare"] for x in marks if x["user"] == u}
        by, day = {}, {}
        for e in mine:
            by[e["activity"]] = by.get(e["activity"], 0) + e.get("minutes", 0)
            d = int(e["date"][8:])
            day[d] = day.get(d, 0) + e.get("minutes", 0)
        count = lambda a: sum(1 for e in mine if e["activity"] == a)
        total = sum(by.values())
        other = sum(by.get(a, 0) for a in NOT_PERFORMANCE)
        out.append({"user": u, "name": name, "days": len(day), "leave": sum(1 for v in st.values() if v == "Leave"), "weekOff": sum(1 for v in st.values() if v == "Week off"),
                    "entries": len(mine), "minutes": total, "others": other, "performance": total - other, "byActivity": by,
                    "grid": [("X" if st.get(d) == "Leave" else "W" if st.get(d) == "Week off" else day.get(d, 0)) for d in range(1, days + 1)],
                    "classes": count("Class"), "students": sum(int(s(e["fields"].get("students")) or 0) for e in mine if e["activity"] == "Class"),
                    "examStudents": sum(int(e["fields"].get("examCount") or 0) for e in mine if e["activity"] == "Exam Admit"),
                    "solved": len({e["fields"].get("complaintId") for e in mine if e["activity"] == "Complaints" and e["fields"].get("sortStatus") == "Solved"}),
                    "issues": sum(1 for e in mine if e.get("issue") == "Yes")})
    out.sort(key=lambda x: x["name"].lower())
    return {"month": month, "daysInMonth": days, "activities": acts, "people": out, "users": [[u, n] for u, n in sorted(people.items(), key=lambda x: x[1].lower())] if admin else []}


def monthly_xlsx(db, qs):
    m = monthly(db, qs)
    hrs = lambda n: round(n / 60.0, 2)
    days = range(1, m["daysInMonth"] + 1)
    summary = {"title": "Summary", "columns": [col("n", "Name")] + [col(k, l, "hours") for k, l in (
        ("d", "Days with entries"), ("x", "Leave (X)"), ("w", "Week off (W)"), ("h", "Total hours"), ("p", "Activity hours"), ("o", "Others hours"),
        ("c", "Classes"), ("s", "Students taught"), ("e", "Exam students"), ("r", "Complaints solved"), ("i", "Issues faced"))] + [col(a, a + " (hours)", "hours") for a in m["activities"]],
        "rows": [[x["name"], x["days"], x["leave"], x["weekOff"], hrs(x["minutes"]), hrs(x["performance"]), hrs(x["others"]), x["classes"], x["students"], x["examStudents"],
                  x["solved"], x["issues"]] + [hrs(x["byActivity"].get(a, 0)) for a in m["activities"]] for x in m["people"]]}
    grid = {"title": "Day wise hours", "columns": [col("n", "Name")] + [col(str(d), str(d), "hours") for d in days] + [col("t", "Total", "hours")],
            "rows": [[x["name"]] + [v if isinstance(v, str) else (hrs(v) or "") for v in x["grid"]] + [hrs(x["minutes"])] for x in m["people"]]}
    who = {x["user"] for x in m["people"]}
    rep = build_report(db, "daily")
    names = {x["name"] for x in m["people"]}
    ents = sorted([e for e in db["dailyEntries"] if e["date"][:7] == m["month"] and e["user"] in who], key=lambda e: (e["date"], e.get("userName", ""), e["timeFrom"]))
    rows = [[e["date"], e.get("userName") or e["user"], e["timeFrom"], e["timeTo"], hrs(e.get("minutes", 0)), e["activity"], e["place"], entry_details(e),
             e.get("issue", "No"), e.get("issueText", "")] for e in ents]
    one = "-" + next(iter(who)) if len(names) == 1 else ""
    return "monthly-report-%s%s.xlsx" % (m["month"], one), xlsx_bytes([summary, grid, {"title": "All entries", "columns": [dict(c, type="hours" if c["key"] == "hours" else c["type"]) for c in rep["columns"]], "rows": rows}])


# ----------------------------------------------------------------- employees from the Daily Entry Report database (shared by both apps)
# On MongoDB the employees always come from there: the people in its "users" collection, the same ones who can sign in. There is
# nothing to set up. AssetDesk only reads the people: names, IDs, roles and contact details are shown as they are and changed in the Daily Entry app. AssetDesk's normal save rewrites whole collections, so it must never be pointed at that database.
EMPLOYEE_DB = os.environ.get("EMPLOYEE_DB", "").strip() or "daily_entry_repor"
EMPLOYEE_SOURCE = {"collection": "users", "fields": {"name": "name", "id": "employeeId", "dept": "", "role": "role", "phone": "phone", "email": "email",
                                                     "branch": "branch", "active": "active"}}
GONE = {"false", "no", "0", "inactive", "resigned", "relieved", "left", "disabled", "deleted", "terminated", "blocked"}
_EMP = {}  # the last read, kept a few minutes so that not every click asks the other database


def employee_source_on(db):
    return bool((db.get("employeeSource") or {}).get("collection"))


def _emp_db():
    if not USE_MONGO:
        raise ApiError("This needs MongoDB Atlas: set MONGODB_URI first")
    if EMPLOYEE_DB == mongo().name:
        raise ApiError("EMPLOYEE_DB (.env or Vercel) must be the Daily Entry database, not AssetDesk's own database")
    return mongo().client[_emp_db_name()]


_REAL = {}


def _emp_db_name():
    """The real name of EMPLOYEE_DB. A database can have been created with a tab or space around its name, which nobody sees in Atlas
    and which .env and Vercel cannot hold, so the name is looked up without them. Nothing there is renamed."""
    if "name" not in _REAL:
        client = mongo().client
        try:
            like = [n for n in client.list_database_names() if n.strip() == EMPLOYEE_DB and n != mongo().name]
        except Exception as e:  # not allowed to list databases
            sys.stderr.write("Database names: %s\n" % str(e)[:200])
            like = []
        like.sort(key=lambda n: n != EMPLOYEE_DB)  # the exact name first ...
        if len(like) > 1:  # ... unless only the other one holds the logins
            like.sort(key=lambda n: client[n][LOGIN_COLL].find_one({}, {"_id": 1}) is None)
        if not like:
            return EMPLOYEE_DB
        _REAL["name"] = like[0]
    return _REAL["name"]


def _emp_read(src):
    """[{name, id, dept, role, phone, email, branch}] of everyone still working there."""
    use = {k: f for k, f in src["fields"].items() if f}
    plain = lambda v: "" if v is None or type(v).__name__ in ("ObjectId", "dict", "list", "bytes") else s(v)
    out, names, ids = [], set(), set()
    for d in _emp_db()[src["collection"]].find({}, dict({f: 1 for f in use.values()}, code=1)).limit(5000):
        p = {k: re.sub(r"\s+", " ", plain(d.get(f)))[:120] for k, f in use.items()}
        if not p.get("name") or ("active" in p and p.pop("active").lower() in GONE):
            continue
        p["id"], p["ref"] = p.get("id") or plain(d.get("code")) or str(d["_id"])[-8:], str(d["_id"])
        if p["id"] in ids:
            p["id"] += "-" + str(d["_id"])[-4:]
        if p["name"].lower() in names:  # products are linked by name, so two people cannot share one
            p["name"] += " (%s)" % p["id"]
        names.add(p["name"].lower())
        ids.add(p["id"])
        p.setdefault("dept", "")
        out.append(p)
    return out


def _emp_cached(src):
    mark = json.dumps(src, sort_keys=True)
    if _EMP.get("mark") != mark or time.time() > _EMP.get("until", 0):
        try:
            got, wait, err = _emp_read(src), 300, ""
        except Exception as e:  # the other database must never stop AssetDesk: keep the employees we already have
            got, wait, err = None, 60, _emp_problem(e)
            sys.stderr.write("Employees from %s: %s\n" % (EMPLOYEE_DB, err))
        _EMP.update(mark=mark, until=time.time() + wait, list=got, error=err)
    return _EMP["list"]


def _emp_problem(e):
    if isinstance(e, ApiError):
        return e.message
    if getattr(e, "code", None) in (13, 8000):
        return ("AssetDesk's database user has no access to '%s'. In Atlas > Database Access, edit that user and add the specific privilege "
                "readWrite on %s, wait a minute and try again." % (EMPLOYEE_DB, EMPLOYEE_DB))
    return "Could not use '%s': %s" % (EMPLOYEE_DB, str(e).split(",")[0][:200])


def apply_employee_source(db):
    """Puts the Daily Entry employees in the people list. The lab / room set here stays; people typed in AssetDesk before are
    kept and marked old, because products or history may still carry their names."""
    db["employeeSource"] = EMPLOYEE_SOURCE if USE_MONGO else {}
    if not employee_source_on(db):
        for p in db["people"]:
            p.pop("old", None)
        return
    got = _emp_cached(db["employeeSource"])
    if not got:
        return
    by_id = {p["id"]: p for p in db["people"] if p.get("src")}
    by_name = {p["name"].lower(): p for p in db["people"]}
    people, used = [], set()
    for g in got:
        cur = by_id.get(g["id"]) or by_name.get(g["name"].lower())
        if cur is not None and id(cur) in used:
            cur = None
        if cur is not None:
            used.add(id(cur))
            for a in db["assets"]:  # a new spelling there is followed here
                if a.get("employee") == cur["name"]:
                    a["employee"], a["dept"] = g["name"], g["dept"]
        people.append(dict(g, location=(cur or {}).get("location", ""), src="daily"))
    holding, ids = {a.get("employee") for a in db["assets"]}, {p["id"] for p in people}
    for p in db["people"]:
        if id(p) in used or (p.get("src") and p["name"] not in holding):
            continue
        p = {k: v for k, v in p.items() if k != "src"}
        while p["id"] in ids:
            p["id"] = "OLD-" + p["id"]
        ids.add(p["id"])
        people.append(dict(p, old=True))
    db["people"] = people


def login_report():
    """Printed when the server starts on a PC, so a wrong name or a missing permission shows before the code goes live."""
    if OLD_LOGINS:
        return "Sign-in: AssetDesk's own old logins" + (" (LOGIN_SOURCE=assetdesk is set)" if USE_MONGO else "")
    try:
        users = load_users(fresh=True)
    except ApiError as e:
        return "SIGN-IN WILL NOT WORK. " + e.message
    admins = [u["username"] for u in users if u["role"] == "admin"]
    try:
        import bcrypt  # noqa: F401
    except ImportError:
        return "SIGN-IN WILL NOT WORK. Run:  pip install -r requirements.txt  and start again."
    return "Sign-in: %d logins from '%s', %d of them admins (%s)%s" % (len(users), EMPLOYEE_DB, len(admins), ", ".join(admins[:10]) or "nobody",
        "" if admins else ". NOBODY CAN OPEN SETTINGS: give somebody the role " + ", ".join(sorted(LOGIN_ADMIN_ROLES)).upper())


def more_get(p, qs):
    """Reads that are not part of the page data. A tuple is a file to download."""
    if p == ["exams"]:
        return {"records": exam_list(), "manual": EXAM_MANUAL}
    if p == ["exams", "export.xlsx"]:
        return exam_export(qs)
    if p[0] == "exams" and len(p) == 2:
        return {"record": {k: v for k, v in exam_get(p[1]).items() if k != "data"}}
    if p[0] == "exams" and len(p) == 3 and p[2] == "file":
        r_ = exam_get(p[1])
        return r_["name"], bytes(r_["data"])
    if p == ["monthly"]:
        return monthly(load_db(), qs)
    if p == ["monthly.xlsx"]:
        return monthly_xlsx(load_db(), qs)
    return None


def set_star(db, asset_id, body):
    """The gold warranty star can be hidden (or shown again) by hand for one product."""
    a = find_asset(db, asset_id)
    a["starOff"] = not body.get("on")
    return ("Warranty star shown for " if body.get("on") else "Warranty star removed from ") + a["name"]


# ----------------------------------------------------------------- import products from Excel / JSON / CSV
IMPORT_FIELDS = [  # (field, column title in the template, example, required)
    ("name", "Product name", "Dell Latitude 5440", True),
    ("category", "Product type", "Laptop", True),
    ("pcat", "Category (ASSET or COMPONENT)", "ASSET", False),
    ("brand", "Brand", "Dell", False),
    ("model", "Model", "Latitude 5440", False),
    ("serial", "Serial number", "DL-LT-55120", False),
    ("purchaseDate", "Purchase date (YYYY-MM-DD)", "2025-04-10", False),
    ("purchaseCost", "Purchase cost", 68500, False),
    ("vendor", "Vendor", "Dell India", False),
    ("invoice", "Invoice number", "INV-2291", False),
    ("warrantyYears", "Warranty (years)", 3, False),
    ("condition", "Condition (Working / Not Working)", "Working", False),
    ("notes", "Notes", "", False),
]
HEADER_ALIASES = {
    "name": ["productname", "name", "product", "item", "itemname", "device", "devicename"],
    "category": ["producttype", "type", "category", "devicetype", "itemtype"],
    "pcat": ["categoryassetorcomponent", "assetorcomponent", "pcat", "kind", "class", "group"],
    "brand": ["brand", "make", "manufacturer"],
    "model": ["model", "modelno", "modelnumber"],
    "serial": ["serialnumber", "serial", "serialno", "sn"],
    "purchaseDate": ["purchasedateyyyymmdd", "purchasedate", "purchasedon", "dateofpurchase", "date"],
    "purchaseCost": ["purchasecost", "cost", "price", "amount", "value"],
    "vendor": ["vendor", "supplier", "vendorsupplier"],
    "invoice": ["invoicenumber", "invoice", "invoiceno", "billno", "billnumber"],
    "warrantyYears": ["warrantyyears", "warranty", "warrantyyrs", "warrantyinyears"],
    "condition": ["conditionworkingnotworking", "condition", "working", "state"],
    "notes": ["notes", "note", "remarks", "comments", "description"],
}
MAX_IMPORT = 2000


def _key(h):
    return re.sub(r"[^a-z0-9]", "", str(h).lower())


MAX_UNZIPPED = 60 * 1024 * 1024  # a small file can unpack to gigabytes and take the server down


def _date_styles(z, names, ns):
    """The cell styles that show a number as a date or time: {style index: "date" / "time" / "both"}."""
    import xml.etree.ElementTree as ET
    if "xl/styles.xml" not in names:
        return {}
    root = ET.fromstring(z.read("xl/styles.xml"))
    custom = {n.get("numFmtId"): n.get("formatCode") or "" for n in root.findall("m:numFmts/m:numFmt", ns)}
    out = {}
    for i, xf in enumerate(root.findall("m:cellXfs/m:xf", ns)):
        fid = xf.get("numFmtId") or "0"
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(fid, "")).lower()
        day = fid in ("14", "15", "16", "17", "22") or bool(re.search("[yd]", code))
        clock = fid in ("18", "19", "20", "21", "22", "45", "46", "47") or bool(re.search("[hs]", code))
        if day or clock:
            out[i] = "both" if day and clock else "date" if day else "time"
    return out


def _excel_when(v, how):
    from datetime import datetime, timedelta
    try:
        d = datetime(1899, 12, 30) + timedelta(seconds=round(float(v) * 86400))
    except (OverflowError, ValueError):
        return v
    if how == "both" and not (d.hour or d.minute or d.second):
        how = "date"
    return d.strftime({"date": "%d/%m/%Y", "time": "%H:%M", "both": "%d/%m/%Y %H:%M"}[how])


def read_xlsx_rows(raw, dates=False):
    """(row number, cell values) of the first sheet of an .xlsx file, with the standard library only.
    With dates, cells formatted as a date or time come back as the text Excel shows (dd/mm/yyyy), not as a number."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ApiError("That is not a valid Excel .xlsx file (old .xls files: open in Excel and Save As .xlsx)")
    if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
        raise ApiError("That Excel file is too large when opened. Split it into smaller files.")
    names = z.namelist()
    when = _date_styles(z, names, ns) if dates else {}
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sheet = "xl/worksheets/sheet1.xml"
    try:  # the first sheet in workbook order
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find("m:sheets/m:sheet", ns).get(rid)
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        for rel in rels:
            if rel.get("Id") == first:
                t = rel.get("Target").lstrip("/")
                sheet = t if t.startswith("xl/") else "xl/" + t
    except (KeyError, AttributeError, ET.ParseError):
        pass
    if sheet not in names:
        raise ApiError("Could not find a sheet in that Excel file")
    rows = []
    for row in ET.fromstring(z.read(sheet)).iter("{%s}row" % ns["m"]):
        vals = {}
        for c in row.findall("m:c", ns):
            ref, t = c.get("r") or "", c.get("t")
            col = 0
            for ch in re.sub(r"\d", "", ref):
                col = col * 26 + ord(ch.upper()) - 64
            col = (col - 1) if col else len(vals)
            v = c.find("m:v", ns)
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            elif t == "b" and v is not None:
                val = v.text == "1"
            elif v is not None and v.text is not None:
                val = v.text
                if t not in ("str", "e"):
                    try:
                        f = float(val)
                        val = int(f) if f.is_integer() else f
                        if int(c.get("s") or 0) in when:
                            val = _excel_when(f, when[int(c.get("s"))])
                    except (ValueError, OverflowError):
                        pass
            else:
                val = ""
            vals[col] = val
        if vals:
            no = int(row.get("r") or 0) or (rows[-1][0] + 1 if rows else 1)
            rows.append((no, [vals.get(i, "") for i in range(max(vals) + 1)]))
    return rows


def import_records(name, raw):
    """Turn an uploaded .xlsx / .json / .csv file into a list of (row number, {header: value})."""
    ext = os.path.splitext(name.lower())[1]
    if ext == ".json":
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError("The JSON file could not be read: %s" % e)
        if isinstance(data, dict):
            data = data.get("products") or data.get("items") or data.get("data") or [data]
        if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
            raise ApiError('JSON must be a list of products, e.g. [{"name": "...", "type": "Laptop"}]')
        return [(i + 1, x) for i, x in enumerate(data)]
    if ext == ".csv":
        import csv
        rows = [(i + 1, x) for i, x in enumerate(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))]
    elif ext in (".xlsx", ".xlsm"):
        rows = read_xlsx_rows(raw)
    else:
        raise ApiError("Upload an Excel (.xlsx), JSON (.json) or CSV (.csv) file")
    rows = [(n, r_) for n, r_ in rows if any(str(x).strip() for x in r_)]
    # the header is the first row with a product / item name column, so a title line above it does no harm
    names = set(HEADER_ALIASES["name"])
    at = next((i for i, (_, r_) in enumerate(rows[:10]) if len([x for x in r_ if str(x).strip()]) > 1 and any(_key(x) in names for x in r_)), 0)
    rows = rows[at:]
    if len(rows) < 2:
        raise ApiError("The file needs a header row and at least one product row")
    head = [str(h).strip() for h in rows[0][1]]
    return [(n, {head[i]: (row[i] if i < len(row) else "") for i in range(len(head)) if head[i]}) for n, row in rows[1:]]


def read_upload(body):
    """The records of the file sent by an import popup: {name, data (base64)}."""
    name = os.path.basename(s(body.get("name"))) or "products.xlsx"
    try:
        raw = base64.b64decode(s(body.get("data")).split(",")[-1], validate=True)
    except (ValueError, TypeError):
        raise ApiError("Could not read the file")
    if not raw:
        raise ApiError("The file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ApiError("File is larger than %d MB" % (MAX_UPLOAD // (1024 * 1024)))
    records = import_records(name, raw)
    if len(records) > MAX_IMPORT:
        raise ApiError("At most %d rows per file" % MAX_IMPORT)
    return records


def excel_date(v):
    if v in (None, ""):
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        from datetime import timedelta
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    t = s(v)
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", t)  # dd/mm/yyyy (India)
        if not m:
            raise ApiError("Purchase date '%s' is not a date (use YYYY-MM-DD)" % t)
        d, mo, y = map(int, m.groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        raise ApiError("Purchase date '%s' is not a real date" % t)


def map_record(db, rec):
    """One imported row -> the body that the Add Product form would send."""
    keys = {_key(k): v for k, v in rec.items()}
    body = {}
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if a in keys and str(keys[a]).strip() != "":
                body[field] = keys[a]
                break
    body = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.items()}
    if not body:
        return None
    if "purchaseDate" in body:
        body["purchaseDate"] = excel_date(body["purchaseDate"])
    if "purchaseCost" in body:
        try:
            body["purchaseCost"] = float(re.search(r"-?\d[\d,]*(\.\d+)?", str(body["purchaseCost"])).group(0).replace(",", ""))
        except (AttributeError, ValueError):
            raise ApiError("Purchase cost '%s' is not a number" % body["purchaseCost"])
    if "warrantyYears" in body:
        m = re.match(r"^\s*(\d+(\.\d+)?)", str(body["warrantyYears"]))
        if not m:
            raise ApiError("Warranty '%s' must be a number of years" % body["warrantyYears"])
        body["warrantyYears"] = int(float(m.group(1)))
    # match the product type to an existing one, ignoring case
    cat = s(body.get("category"))
    for c in db["categories"]:
        if c.lower() == cat.lower():
            cat = c
    body["category"] = cat
    want = s(body.get("pcat")).upper()
    if want.startswith("COMP"):
        body["pcat"] = "COMPONENT"
    elif want.startswith("ASS"):
        body["pcat"] = "ASSET"
    else:
        body["pcat"] = "COMPONENT" if cat in db["categories"] and cat_type(db, cat) == "Component" else "ASSET"
    cond = s(body.get("condition")).lower().replace("-", " ")
    body["condition"] = "Not Working" if cond in ("not working", "no", "false", "0", "broken", "dead", "faulty") else "Working"
    body["bulkNote"] = "Imported from file"
    return body


def import_products(db, body):
    records = read_upload(body)
    added, skipped = [], []
    admin = ACTOR["role"] == "admin"
    for row_no, rec in records:
        try:
            one = map_record(db, rec)
            if one is None:
                continue
            if admin:
                add_product(db, one)
                added.append(db["assets"][-1]["id"])
            else:
                request_product(db, one, "single")
                added.append(db["requests"][-1]["id"])
        except ApiError as e:
            nm = next((v for k, v in rec.items() if _key(k) in HEADER_ALIASES["name"] and str(v).strip()), "")
            skipped.append({"row": row_no, "name": s(nm), "error": e.message})
    if not added and not skipped:
        raise ApiError("No products found in the file")
    what = "added to Inventory" if admin else "sent to the admin as requests"
    msg = "%d product%s %s" % (len(added), "" if len(added) == 1 else "s", what)
    if skipped:
        msg += ", %d row%s skipped" % (len(skipped), "" if len(skipped) == 1 else "s")
    return {"message": msg, "imported": added, "skipped": skipped}


def import_template():
    """The Excel template offered in the Import popup (headers, two example rows and a list of product types)."""
    cols = [{"key": f, "label": t, "type": "number" if isinstance(ex, (int, float)) else "text"} for f, t, ex, _ in IMPORT_FIELDS]
    rows = [[ex for _, _, ex, _ in IMPORT_FIELDS],
            ["Logitech K120 Keyboard", "Keyboard", "COMPONENT", "Logitech", "K120", "", "2025-05-02", 700, "Logitech", "INV-2302", 1, "Working", "for Lab 1"]]
    return xlsx_bytes([{"title": "Products", "columns": cols, "rows": rows}])


# ----------------------------------------------------------------- import into cupboards / shelves / boxes
STORE_ALIASES = {
    "name": HEADER_ALIASES["name"], "quantity": ["quantity", "qty", "nos", "noofitems", "count", "units"],
    "category": HEADER_ALIASES["category"], "condition": HEADER_ALIASES["condition"], "remarks": HEADER_ALIASES["notes"],
    "brand": HEADER_ALIASES["brand"] + ["brandmodel"], "model": HEADER_ALIASES["model"], "serial": HEADER_ALIASES["serial"],
    "productId": ["productid", "assetid"], "shelf": ["shelf", "shelfname", "shelfno", "rack"], "box": ["box", "boxname", "boxno"],
}
PRODUCT_ONLY = {_key(a) for k in ("pcat", "purchaseDate", "purchaseCost", "vendor", "invoice", "warrantyYears") for a in HEADER_ALIASES[k]}
CONDITION_WORDS = {"working": "Working", "good": "Working", "ok": "Working", "yes": "Working", "not working": "Not Working", "notworking": "Not Working",
                   "faulty": "Not Working", "broken": "Not Working", "bad": "Not Working", "no": "Not Working", "new": "New", "empty": "Empty"}


def _store_place(db, target, shelf, box, last):
    """The place id for one row. A shelf or box named in the sheet that does not exist yet is created in the cupboard."""
    cb, sh, bx = place_path(db, target)
    if sh:  # a shelf or box was chosen: every row goes there
        if shelf and shelf.lower() != sh["name"].lower():
            raise ApiError("This row is for shelf '%s', not '%s'. Import into the cupboard to use the Shelf column." % (shelf, sh["name"]))
        if bx:
            if box and box.lower() != bx["name"].lower():
                raise ApiError("This row is for box '%s', not '%s'" % (box, bx["name"]))
            return target
        parent = sh["id"]
    else:
        shelf = shelf or last.get("shelf", "")  # like the paper register: the shelf is written once, above its items
        if not shelf:
            raise ApiError("Shelf is required (fill the Shelf column, or choose a shelf in the popup)")
        parent = _child(db, "shelf", shelf, cb["id"])
        last["shelf"] = shelf
    return _child(db, "box", box, parent) if box else parent


def _child(db, kind, name, parent):
    find = lambda: next((x for x in db["storage"] if x["kind"] == kind and x.get("parent") == parent and x["name"].lower() == name.lower()), None)
    if not find():
        storage_add(db, kind, {"name": name, "parent": parent})
    return find()["id"]


def import_storage(db, body):
    """Read an Excel / CSV / JSON sheet into a cupboard, shelf or box. dryRun: only check the rows, nothing is saved.
    With register, each row is also added to the Products list and linked to its place."""
    target = _place(db, s(body.get("target")))["id"]
    register = bool(body.get("register"))
    if register and ACTOR["role"] != "admin":
        raise ApiError("Only an admin can add rows to the Products list", 403)
    records = read_upload(body)
    heads = [h for h in dict.fromkeys(k for _, rec in records for k in rec)]
    alias = {a: f for f, names in STORE_ALIASES.items() for a in names}
    if not any(alias.get(_key(h)) in ("name", "productId") for h in heads):
        raise ApiError("No 'Item name' column found. Row 1 must hold the column names; download the template to see them.")
    ignored = [h for h in heads if _key(h) not in alias and not (register and _key(h) in PRODUCT_ONLY)]
    seen_key = lambda i: tuple(s(i.get(k)).lower() for k in ("place", "name", "quantity", "category", "condition", "remarks"))
    before = {seen_key(i) for i in db["storeItems"]}
    clean = []
    for row_no, rec in records:
        one = {}
        for h, v in rec.items():
            f = alias.get(_key(h))
            if f and s(v) and not one.get(f):
                one[f] = s(v)
        if one:
            clean.append((row_no, rec, one))
    # a "Serial No" column that just counts 1, 2, 3 ... is a row number, not a serial number
    if len(clean) > 1 and all(o.get("serial") == str(i + 1) for i, (_, _, o) in enumerate(clean)):
        for _, rec, o in clean:
            o.pop("serial")
            for h in [h for h in rec if alias.get(_key(h)) == "serial"]:
                rec.pop(h)
    out, last, n_new = [], {}, len(db["storage"])
    for row_no, rec, one in clean:
        marks = {k: len(db[k]) for k in ("storage", "storeItems", "assets", "movements", "categories")}
        line = {"row": row_no, "name": one.get("name") or one.get("productId", ""), "quantity": one.get("quantity") or "1", "category": one.get("category", ""), "error": ""}
        try:
            check_text(one.get("name") or one.get("productId"), "Item name", 120, True)
            if not QTY_RE.match(line["quantity"]):
                raise ApiError(QTY_HELP)
            cond = "" if one.get("condition", "").lower() in ("-", "na", "n/a") else one.get("condition", "")
            if cond and cond.lower().replace("-", " ") not in CONDITION_WORDS:
                raise ApiError("Condition '%s' must be one of: %s" % (cond, ", ".join(ITEM_CONDITIONS)))
            cond = CONDITION_WORDS.get(cond.lower().replace("-", " "), "")
            place = _store_place(db, target, one.get("shelf", ""), one.get("box", ""), last)
            line["place"] = place_label(db, place)
            item = {"place": place, "name": one.get("name", ""), "quantity": line["quantity"], "category": one.get("category", ""), "condition": cond,
                    "remarks": one.get("remarks", ""), "productId": one.get("productId", "")}
            if register and not item["productId"]:
                if not item["category"]:
                    raise ApiError("Product type is required to add it to the Products list")
                qty = check_whole(line["quantity"], "Quantity", 1, MAX_BULK)
                if qty > 1 and one.get("serial"):
                    raise ApiError("One serial number cannot be used for %d products: use one row per product" % qty)
                if cond == "Empty":
                    raise ApiError("Condition must be Working or Not Working for a product")
                item.update(quantity="1", category="", condition="")
                if seen_key(item) in before:
                    raise ApiError("Already stored in %s" % line["place"])
                for _ in range(qty):
                    add_product(db, dict(map_record(db, rec), condition="Not Working" if cond == "Not Working" else "Working"))
                    store_item_add(db, dict(item, productId=db["assets"][-1]["id"]))
            else:
                if not item["productId"]:  # details that a plain item has no field for are kept in the remarks
                    extra = " ".join(x for x in (one.get("brand", ""), one.get("model", "")) if x)
                    extra = " · ".join(x for x in (extra, "SN " + one["serial"] if one.get("serial") else "") if x)
                    item["remarks"] = " · ".join(x for x in (extra, item["remarks"]) if x)
                if seen_key(item) in before:
                    raise ApiError("Already stored in %s" % line["place"])
                store_item_add(db, item)
        except ApiError as e:
            line["error"] = e.message
            for k, n in marks.items():
                del db[k][n:]
        out.append(line)
    good = [x for x in out if not x["error"]]
    made = [x["kind"] + " '" + x["name"] + "'" for x in db["storage"][n_new:]]
    if not out:
        raise ApiError("No items found in the file")
    if body.get("dryRun"):
        return {"dryRun": True, "rows": out, "good": len(good), "bad": len(out) - len(good), "creates": made, "ignored": ignored}
    if not good:
        raise ApiError("Nothing was added: every row has a problem")
    msg = "%d row%s added to %s" % (len(good), "" if len(good) == 1 else "s", place_label(db, target))
    if len(out) > len(good):
        msg += ", %d skipped" % (len(out) - len(good))
    return {"message": msg, "rows": out, "good": len(good), "bad": len(out) - len(good), "creates": made, "ignored": ignored}


def storage_template():
    cols = [col(k, t) for k, t in (("name", "Item name"), ("quantity", "Quantity"), ("shelf", "Shelf"), ("box", "Box"), ("category", "Product type"),
                                   ("brand", "Brand"), ("model", "Model"), ("serial", "Serial number"), ("condition", "Condition"),
                                   ("remarks", "Remarks"))]
    return xlsx_bytes([{"title": "Items", "columns": cols, "rows": [
        ["ADSL Modem", "5", "Shelf 1", "", "Router", "D-Link", "DSL-2750U", "", "Working", "n/w demo"],
        ["HDMI Cable", "4 & 2", "Shelf 2", "Cable box", "Cable", "", "", "", "New", ""]]}])


def set_condition(db, asset_id, body):
    a = find_asset(db, asset_id)
    cond = "Not Working" if body.get("condition") == "Not Working" else "Working"
    if a.get("status") == "Dead" and cond == "Working":
        raise ApiError("A dead product cannot be marked working")
    if a.get("status") == "Repair" and cond == "Working":
        raise ApiError("Resolve the open maintenance case to mark it working")
    a["condition"] = cond
    a["conditionBy"] = actor()
    return a["name"] + " marked " + cond.lower()


def update_product(db, asset_id, body):
    o = find_asset(db, asset_id)
    a = dict(o)
    for k in PRODUCT_FIELDS:
        if k in body:
            a[k] = s(body.get(k))
    a["purchaseCost"] = num(body.get("purchaseCost", o.get("purchaseCost")))
    a["location"] = s(body.get("location", o.get("location"))) or STORE
    a["status"] = s(body.get("status", o.get("status"))) or "Available"
    a["condition"] = s(body.get("condition", o.get("condition"))) or "Working"
    a["employee"] = s(body.get("employee", o.get("employee")))
    if "invoiceFile" in body:
        a["invoiceFile"] = clean_file(body.get("invoiceFile"))
    if "photo" in body:
        a["photo"] = clean_photo(body.get("photo"))
    if "starOff" in body:
        a["starOff"] = bool(body.get("starOff"))
    a["updatedBy"] = actor()
    if not a["name"]:
        raise ApiError("Product name is required")
    if not a["category"]:
        raise ApiError("Select a product type")
    check_product(db, a, body, o)
    apply_warranty(a, body, o)
    if a["category"] not in db["categories"]:
        db["categories"].append(a["category"])
        db["catTypes"][a["category"]] = "Component" if body.get("pcat") == "COMPONENT" else "Asset"
    if a["location"] != STORE and a["location"] not in db["labs"]:
        raise ApiError("Unknown location")
    if a["status"] not in STATUSES:
        raise ApiError("Unknown status")
    if a["status"] == "Dead":
        a["condition"] = "Not Working"
        if o.get("status") != "Dead":
            a.update(deadDate=today(), deadBy=actor(), deadReason=a.get("deadReason") or "Marked dead in the edit form")
    elif o.get("status") == "Dead":
        for k in ("deadDate", "deadBy", "deadReason"):
            a.pop(k, None)
    if a["employee"]:
        p = find_person(db, name=a["employee"])
        if not p:
            raise ApiError("Unknown employee")
        a["dept"] = p.get("dept", "")
    else:
        a["dept"] = ""
    derive_status(db, a)
    if o.get("location") != a["location"] or (o.get("employee") or "") != a["employee"]:
        if a["employee"] and o.get("employee") != a["employee"]:
            a["assignedDate"] = today()
            action = "Assigned"
        elif not a["employee"] and o.get("employee"):
            action = "Returned to store"
        else:
            action = "Transferred"
        if not a["employee"]:
            a["assignedDate"] = ""
        to = a["employee"] + " · " + a["dept"] + " · " + a["location"] if a["employee"] else a["location"]
        db["movements"].append({"date": today(), "assetId": asset_id, "action": action, "from": place_of(o),
                                "to": to, "notes": "Changed from product edit form"})
    o.update(a)
    return "Product updated"


def delete_product(db, asset_id):
    find_asset(db, asset_id)
    db["assets"] = [x for x in db["assets"] if x["id"] != asset_id]
    for sy in db["systems"]:
        sy["assetIds"] = [i for i in sy["assetIds"] if i != asset_id]
    return "Product deleted"


def assign(db, body):
    a = find_asset(db, s(body.get("assetId")))
    if a.get("status") == "Dead":
        raise ApiError("A dead product cannot be moved")
    act = s(body.get("action"))
    if act not in ASSIGN_ACTIONS:
        raise ApiError("Unknown action")
    dt = check_date(body.get("date"), "Effective date", future=True) or today()
    notes = check_text(body.get("notes"), "Notes", 1000)
    frm = place_of(a)
    if act == "Assign to employee":
        p = find_person(db, name=s(body.get("person")))
        if not p:
            raise ApiError("Choose an employee")
        if a.get("status") == "Repair":
            raise ApiError("Device is under repair — resolve the maintenance case first")
        # an employee without a location keeps the device where it is
        a.update(employee=p["name"], dept=p.get("dept", ""), location=p.get("location") or a.get("location") or STORE,
                 status="Assigned", assignedDate=dt)
        to = p["name"] + " · " + p.get("dept", "") + " · " + a["location"]
    else:
        loc = STORE if act == "Return to store" else s(body.get("location"))
        if not loc:
            raise ApiError("Choose the new location")
        if loc != STORE and loc not in db["labs"]:
            raise ApiError("Unknown location")
        if act == "Transfer location" and loc == a.get("location"):
            raise ApiError("New location is the same as the current location")
        a["location"] = loc
        if act == "Return to store":
            a.update(employee="", dept="", assignedDate="")
            to = "Store · " + loc
        else:
            to = loc
        derive_status(db, a)
    db["movements"].append({"date": dt, "assetId": a["id"], "action": act, "from": frm, "to": to, "notes": notes})
    prune_systems(db, a)
    return "Asset movement recorded"


def system_of(db, asset_id):
    return next((x for x in db["systems"] if asset_id in x["assetIds"]), None)


def prune_systems(db, a):
    """Keep systems honest: a part must sit, unassigned, in the system's own lab."""
    for sy in db["systems"]:
        if a["id"] in sy["assetIds"] and (a.get("employee") or a.get("location") != sy["lab"]):
            sy["assetIds"] = [i for i in sy["assetIds"] if i != a["id"]]


def place_in_lab(db, a):
    sy = system_of(db, a["id"])
    return a["location"] + (" · " + sy["name"] if sy else "")


def shift_in_lab(db, a, sy, dt, notes):
    """Move a product between systems of the same lab (sy = None means 'Not in a system')."""
    frm = place_in_lab(db, a)
    for x in db["systems"]:
        x["assetIds"] = [i for i in x["assetIds"] if i != a["id"]]
    if sy:
        sy["assetIds"].append(a["id"])
    to = place_in_lab(db, a)
    if frm != to:
        db["movements"].append({"date": dt, "assetId": a["id"], "action": "Shift system", "from": frm, "to": to, "notes": notes})
    return frm != to


def move_many(db, body):
    """Basket drop on the Assignments page: move several products at once.
    target = {"type": "employee", "id": EMP} | {"type": "location", "name": LOC} | {"type": "inventory"}
             | {"type": "system", "id": SYS}  (put the products into that system, moving them to its lab first).
    Dropping on a location the product is already in takes it out of its system ("Not in a system").
    All or nothing: if any product cannot move, nothing is saved."""
    ids = [s(i) for i in body.get("assetIds") or []]
    if not ids:
        raise ApiError("The basket is empty")
    t = body.get("target") or {}
    kind = s(t.get("type"))
    dt = check_date(body.get("date"), "Effective date", future=True) or today()
    notes = check_text(body.get("notes"), "Notes", 1000) or "Moved with the basket"
    if kind == "employee":
        p = find_person(db, pid=s(t.get("id")))
        if not p:
            raise ApiError("Unknown employee")
        req = {"action": "Assign to employee", "person": p["name"]}
        dest = p["name"]
    elif kind == "location":
        loc = s(t.get("name"))
        if loc not in db["labs"]:
            raise ApiError("Unknown location")
        req = {"action": "Transfer location", "location": loc}
        dest = loc
    elif kind == "inventory":
        req = {"action": "Return to store"}
        dest = STORE
    elif kind == "system":
        target_sys = next((x for x in db["systems"] if x["id"] == s(t.get("id"))), None)
        if not target_sys:
            raise ApiError("Unknown system")
        req = {"action": "Transfer location", "location": target_sys["lab"]}
        dest = target_sys["lab"] + " · " + target_sys["name"]
    else:
        raise ApiError("Unknown drop target")
    moved = 0
    target_sys = target_sys if kind == "system" else None
    for i in ids:
        a = find_asset(db, i)
        if kind == "employee" and a.get("employee") == req["person"]:
            continue
        if kind == "location" and a.get("location") == dest and not a.get("employee"):
            if system_of(db, i):  # same lab: take it out of its system
                if a.get("status") == "Dead":
                    raise ApiError(a["name"] + ": A dead product cannot be moved")
                shift_in_lab(db, a, None, dt, notes)
                moved += 1
            continue
        if kind == "system":
            if i in target_sys["assetIds"]:
                continue
            if a.get("status") == "Dead":
                raise ApiError(a["name"] + ": A dead product cannot be moved")
            if a.get("location") != target_sys["lab"] or a.get("employee"):
                had = a.get("employee")
                orig_from = place_of(a)
                if had and a.get("location") == target_sys["lab"]:
                    a["location"] = STORE
                try:
                    assign(db, dict(req, assetId=i, date=dt, notes=notes))
                except ApiError as e:
                    raise ApiError(a["name"] + ": " + e.message)
                if had:
                    db["movements"][-1]["from"] = orig_from
                    a.update(employee="", dept="", assignedDate="")
                    derive_status(db, a)
                db["movements"][-1]["to"] = dest
                for x in db["systems"]:
                    x["assetIds"] = [k for k in x["assetIds"] if k != i]
                target_sys["assetIds"].append(i)
            else:
                shift_in_lab(db, a, target_sys, dt, notes)
            moved += 1
            continue
        if kind == "inventory" and a.get("location") == STORE and not a.get("employee"):
            continue
        had_employee = kind == "location" and a.get("employee")
        orig_from = place_of(a)
        if had_employee and a.get("location") == dest:
            a["location"] = STORE  # same room: only taking it off the employee
        try:
            assign(db, dict(req, assetId=i, date=dt, notes=notes))
        except ApiError as e:
            raise ApiError(a["name"] + ": " + e.message)
        if had_employee:
            # moving a device into a location takes it off the employee
            db["movements"][-1]["from"] = orig_from
            a.update(employee="", dept="", assignedDate="")
            derive_status(db, a)
            prune_systems(db, a)
        moved += 1
    if not moved:
        raise ApiError("Those products are already at " + dest)
    return "%d product%s moved to %s" % (moved, "" if moved == 1 else "s", dest)


# ----------------------------------------------------------------- trash (dead stock) and lifetime

def to_date(v):
    try:
        return date.fromisoformat(s(v)[:10])
    except ValueError:
        return None


def span_text(days):
    y, rest = divmod(max(0, days), 365)
    m, d = divmod(rest, 30)
    parts = [("%d yr" % y) if y else "", ("%d mo" % m) if m else "", ("%d d" % d) if d and not y else ""]
    return " ".join(x for x in parts if x) or "0 d"


def place_kind(db, v):
    """What a "from" / "to" text in the movement log means: inventory, a location (or a system in it) or an employee."""
    v = s(v)
    head = v.split(" · ")[0]
    if not v or v in ("—", "-", "Trash") or head == STORE or head.startswith("Store"):
        return "inventory"
    if head in db["labs"]:
        return "location"
    return "employee" if " · " in v else "location"


def move_kind(db, m):
    act = m.get("action", "")
    if act == "Moved to Trash":
        return "dead"
    if act in ("Assign to employee", "Assigned"):
        return "employee"
    if act in ("Return to store", "Restored from Trash"):
        return "inventory"
    return place_kind(db, m.get("to"))


def lifetime(db, a):
    """Alive period, cost and usage of one product, worked out from its purchase date, movements and repairs."""
    moves = [m for m in db["movements"] if m.get("assetId") == a["id"] and to_date(m.get("date"))]
    moves.sort(key=lambda m: m["date"])
    start = to_date(a.get("purchaseDate")) or (to_date(moves[0]["date"]) if moves else None) or date.today()
    end = (to_date(a.get("deadDate")) if a.get("status") == "Dead" else None) or date.today()
    end = max(end, start)
    alive = (end - start).days
    days = {"inventory": 0, "location": 0, "employee": 0}
    # before its first recorded movement the product was where that movement took it from
    t, st = start, place_kind(db, moves[0].get("from")) if moves else ("employee" if a.get("employee") else
                                                                   "inventory" if a.get("location") == STORE else "location")
    for m in moves:
        d = min(max(to_date(m["date"]), start), end)
        if st in days:
            days[st] += (d - t).days
        t, st = d, move_kind(db, m)
    if st in days:
        days[st] += (end - t).days
    people = []
    for m in moves:
        for side in ("from", "to"):
            v = s(m.get(side))
            if (side == "to" and move_kind(db, m) == "employee") or (side == "from" and place_kind(db, v) == "employee"):
                n = v.split(" · ")[0]
                if n and n not in people:
                    people.append(n)
    if a.get("employee") and a["employee"] not in people:
        people.append(a["employee"])
    repairs = [x for x in db["maintenance"] if x.get("assetId") == a["id"]]
    repair_cost = sum(num(x.get("cost")) for x in repairs)
    cost = num(a.get("purchaseCost"))
    used = days["location"] + days["employee"]
    return {"start": start.isoformat(), "end": end.isoformat(), "aliveDays": alive, "alive": span_text(alive),
            "cost": cost, "repairs": len(repairs), "repairCost": repair_cost, "totalCost": cost + repair_cost,
            "costPerMonth": round((cost + repair_cost) / max(1, alive) * 30, 2),
            "days": days, "usedDays": used, "usagePct": round(100 * used / alive) if alive else 0,
            "employees": people, "moves": len(moves),
            "warrantyLeft": bool(a.get("warranty") and to_date(a.get("warranty")) and to_date(a.get("warranty")) > end)}


def trash_products(db, body):
    ids = [s(i) for i in body.get("assetIds") or []]
    if not ids:
        raise ApiError("Nothing to move to Trash")
    reason = check_text(body.get("reason"), "Reason", 300) or "Not working / end of life"
    dt = check_date(body.get("date"), "Dead on") or today()
    done = 0
    for i in ids:
        a = find_asset(db, i)
        if a.get("status") == "Dead":
            continue
        frm = place_of(a)
        a.update(status="Dead", condition="Not Working", employee="", dept="", assignedDate="", location=STORE,
                 deadDate=dt, deadReason=reason, deadBy=actor())
        prune_systems(db, a)
        db["movements"].append({"date": dt, "assetId": a["id"], "action": "Moved to Trash", "from": frm, "to": "Trash",
                                "notes": reason})
        done += 1
    if not done:
        raise ApiError("Those products are already in Trash")
    return "%d product%s moved to Trash" % (done, "" if done == 1 else "s")


def restore_product(db, asset_id):
    a = find_asset(db, asset_id)
    if a.get("status") != "Dead":
        raise ApiError("This product is not in Trash")
    for k in ("deadDate", "deadBy", "deadReason"):
        a.pop(k, None)
    a.update(status="Available", condition="Working", location=STORE, employee="", dept="")
    derive_status(db, a)
    db["movements"].append({"date": today(), "assetId": a["id"], "action": "Restored from Trash", "from": "Trash",
                            "to": STORE, "notes": "Back in service"})
    return a["name"] + " restored to Inventory"


# ----------------------------------------------------------------- staff product requests

def next_request_id(db):
    nums = [int(x["id"][4:]) for x in db["requests"] if re.match(r"^REQ-\d+$", x.get("id", ""))]
    return "REQ-" + str(max([0] + nums) + 1).zfill(3)


def request_product(db, body, kind):
    """Staff cannot add products directly: the form is checked, then saved as a request for an admin."""
    payload = {k: v for k, v in body.items() if k not in ("bulkNote",)}
    if kind == "single":
        payload.pop("id", None)  # the ID is given when the admin approves
    trial = copy.deepcopy(db)
    (add_products_bulk if kind == "bulk" else add_product)(trial, dict(payload))  # raises ApiError if invalid
    req = {"id": next_request_id(db), "kind": kind, "payload": payload, "status": "Pending",
           "requestedBy": actor(), "requestedOn": today(), "decidedBy": "", "decidedOn": "", "note": "", "result": ""}
    db["requests"].append(req)
    qty = int(body.get("quantity") or 0) if kind == "bulk" else 1
    return "Request %s sent to admin for approval (%s%s)" % (req["id"], ("%d × " % qty) if qty > 1 else "", s(body.get("name")))


def decide_request(db, rid, approve, body):
    req = next((x for x in db["requests"] if x["id"] == rid), None)
    if not req:
        raise ApiError("Request not found", 404)
    if req["status"] != "Pending":
        raise ApiError("This request was already " + req["status"].lower())
    req.update(decidedBy=actor(), decidedOn=today(), note=s(body.get("note")))
    if not approve:
        req["status"] = "Rejected"
        return "Request %s rejected" % rid
    before = {a["id"] for a in db["assets"]}
    payload = dict(req["payload"])
    try:
        if req["kind"] == "bulk":
            add_products_bulk(db, payload)
        else:
            add_product(db, payload)
    except ApiError as e:
        raise ApiError("Cannot approve: " + e.message)
    new_ids = [a["id"] for a in db["assets"] if a["id"] not in before]
    for a in db["assets"]:
        if a["id"] in new_ids:
            a["addedBy"], a["approvedBy"] = req["requestedBy"], actor()
    for m in db["movements"]:
        if m.get("assetId") in new_ids and m.get("action") == "Added to register" and "by" not in m:
            m["notes"] = ((m.get("notes") or "") + " · " if m.get("notes") else "") + \
                "Requested by %s (%s), approved by %s" % (req["requestedBy"], rid, actor())
    req["status"] = "Approved"
    req["result"] = new_ids[0] if len(new_ids) == 1 else "%s to %s" % (new_ids[0], new_ids[-1])
    return "Request %s approved: %s added" % (rid, req["result"])


# ----------------------------------------------------------------- stock transactions

def tx_from_body(body):
    t = {"type": s(body.get("type")) or TX_TYPES[0], "date": s(body.get("date")) or today(),
         "item": s(body.get("item")), "quantity": num(body.get("quantity")),
         "reference": s(body.get("reference")), "vendor": s(body.get("vendor")), "notes": s(body.get("notes"))}
    check_text(t["item"], "Item / asset name", 120, True)
    t["quantity"] = check_whole(body.get("quantity"), "Quantity", 1, 100000)
    check_date(t["date"], "Date")
    check_text(t["reference"], "Invoice / reference", 80)
    check_text(t["vendor"], "Vendor / source", 80)
    check_text(t["notes"], "Notes", 1000)
    return t


def tx_index(db, i):
    i = int(i)
    if i < 0 or i >= len(db["transactions"]):
        raise ApiError("Transaction not found", 404)
    return i


# ----------------------------------------------------------------- maintenance

def maint_from_body(db, body):
    m = {"assetId": s(body.get("assetId")), "issue": s(body.get("issue")), "date": s(body.get("date")) or today(),
         "vendor": s(body.get("vendor")), "cost": num(body.get("cost")),
         "status": s(body.get("status")) or "Open", "resolution": s(body.get("resolution"))}
    find_asset(db, m["assetId"])
    check_text(m["issue"], "Issue description", 500, True)
    check_date(m["date"], "Reported date")
    m["cost"] = check_amount(body.get("cost"), "Cost")
    check_text(m["vendor"], "Vendor / technician", 80)
    check_text(m["resolution"], "Resolution notes", 1000)
    if m["status"] not in MAINT_STATUSES:
        raise ApiError("Unknown status")
    return m


def find_maint(db, mid):
    m = next((x for x in db["maintenance"] if x["id"] == mid), None)
    if not m:
        raise ApiError("Maintenance case not found", 404)
    return m


def next_maint_id(db):
    nums = [int(x["id"][4:]) for x in db["maintenance"] if re.match(r"^MNT-\d+$", x.get("id", ""))]
    return "MNT-" + str(max([0] + nums) + 1).zfill(3)


# ----------------------------------------------------------------- employees, locations, categories, systems

def person_from_body(db, body, current=None):
    p = {"id": s(body.get("id")), "name": s(body.get("name")), "dept": s(body.get("dept")),
         "location": s(body.get("location"))}
    check_text(p["name"], "Full name", 80, True)
    check_text(p["dept"], "Department", 60, True)
    if not current and p["id"] and not ID_RE.match(p["id"]):
        raise ApiError("Employee ID: letters, numbers, dot, dash, slash or underscore (at most 30)")
    # products are linked to an employee by name, so two people cannot share one
    if any(x is not current and x["name"].lower() == p["name"].lower() for x in db["people"]):
        raise ApiError("An employee named %s already exists" % p["name"])
    if p["location"] and p["location"] not in db["labs"]:
        raise ApiError("Unknown location")
    return p


def rename_location(db, old, new):
    for a in db["assets"]:
        if a.get("location") == old:
            a["location"] = new
    for p in db["people"]:
        if p.get("location") == old:
            p["location"] = new
    for sy in db["systems"]:
        if sy.get("lab") == old:
            sy["lab"] = new


def system_from_body(db, body, current=None):
    loc = current["lab"] if current else s(body.get("location"))
    if loc not in db["labs"]:
        raise ApiError("Unknown location")
    name = check_text(body.get("name"), "System name", 60, True)
    if any(x["lab"] == loc and x is not current and x["name"].lower() == name.lower() for x in db["systems"]):
        raise ApiError("A system with this name already exists at this location")
    taken = {i for x in db["systems"] if x is not current for i in x["assetIds"]}
    ids = [s(i) for i in body.get("assetIds") or []]
    for i in ids:
        a = find_asset(db, i)
        if a.get("location") != loc:
            raise ApiError(a["name"] + " is not at " + loc)
        if i in taken:
            raise ApiError(a["name"] + " is already in another system")
    return loc, name, ids


# ----------------------------------------------------------------- reports

def days_to(d):
    try:
        return (date.fromisoformat(d) - date.today()).days
    except (TypeError, ValueError):
        return None


def log_entries(db):
    o = []
    for m in db["movements"]:
        o.append({"k": "Movement", "date": m.get("date", ""), "event": m.get("action", ""), "id": m.get("assetId", ""),
                  "move": (m.get("from") or "—") + " → " + (m.get("to") or "—"), "info": m.get("notes", ""),
                  "by": m.get("by", "")})
    for i, t in enumerate(db["transactions"]):
        o.append({"k": "Stock", "date": t.get("date", ""), "event": t.get("type", ""),
                  "item": t.get("item", "") + (" × " + str(t["quantity"]) if t.get("quantity") else ""),
                  "move": "—", "info": " · ".join(x for x in [t.get("reference"), t.get("vendor"), t.get("notes")] if x),
                  "tx": i, "by": t.get("by", "")})
    for m in db["maintenance"]:
        o.append({"k": "Maintenance", "date": m.get("date", ""), "event": "Maintenance · " + m.get("status", ""),
                  "id": m.get("assetId", ""), "move": "—",
                  "info": " · ".join(x for x in [m.get("issue"), m.get("vendor"), ("₹" + str(m["cost"])) if m.get("cost") else ""] if x),
                  "by": m.get("updatedBy") or m.get("by", "")})
    o.reverse()
    o.sort(key=lambda e: e["date"] or "", reverse=True)
    return o


def filter_logs(db, logs, q="", kind="", frm="", to="", status=""):
    q = (q or "").lower()
    assets = {a["id"]: a for a in db["assets"]}
    out = []
    for e in logs:
        a = assets.get(e.get("id"))
        if status and not (a and a["status"] == status):
            continue
        if kind and e["k"] != kind:
            continue
        if frm and e["date"] < frm:
            continue
        if to and e["date"] > to:
            continue
        hay = " ".join(str(x or "") for x in [e["event"], a and a["name"], a and a.get("serial"), a and a.get("employee"),
                                               e.get("id"), e.get("item"), e["move"], e["info"]]).lower()
        if q and q not in hay:
            continue
        out.append(e)
    return out


def stats(db):
    a = db["assets"]
    cnt = lambda f: sum(1 for x in a if f(x))
    t = date.today()
    months = []
    for i in range(6, -1, -1):
        y, m = t.year, t.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append((f"{y}-{m:02d}", date(y, m, 1).strftime("%b")))
    chart = []
    for key, label in months:
        received = sum(num(x.get("quantity")) for x in db["transactions"]
                       if (x.get("date") or "").startswith(key) and re.search("Purchase|Stock In", x.get("type", ""), re.I))
        received += sum(1 for x in db["movements"] if (x.get("date") or "").startswith(key) and x.get("action") == "Added to register")
        assigned = sum(1 for x in db["movements"] if (x.get("date") or "").startswith(key) and re.match("assign", x.get("action", ""), re.I))
        chart.append({"label": label, "received": received, "assigned": assigned})
    summary = []
    for typ in ["Asset", "Component"]:
        for c in db["categories"]:
            if cat_type(db, c) != typ:
                continue
            items = [x for x in a if x.get("category") == c]
            row = {"category": c, "type": typ, "total": len(items),
                   "working": sum(1 for x in items if x.get("condition") != "Not Working"),
                   "notWorking": sum(1 for x in items if x.get("condition") == "Not Working")}
            for st in STATUSES:
                row[st] = sum(1 for x in items if x.get("status") == st)
            summary.append(row)
    return {
        "total": len(a),
        "assets": cnt(lambda x: cat_type(db, x.get("category")) == "Asset"),
        "components": cnt(lambda x: cat_type(db, x.get("category")) == "Component"),
        "working": cnt(lambda x: x.get("condition") != "Not Working"),
        "notWorking": cnt(lambda x: x.get("condition") == "Not Working"),
        "byStatus": {st: cnt(lambda x, st=st: x.get("status") == st) for st in STATUSES},
        "maintOpen": sum(1 for m in db["maintenance"] if m.get("status") != "Resolved"),
        "maintDone": sum(1 for m in db["maintenance"] if m.get("status") == "Resolved"),
        "warrantySoon": cnt(lambda x: x.get("warranty") and days_to(x["warranty"]) is not None and 0 <= days_to(x["warranty"]) <= 60),
        "chart": chart,
        "categorySummary": summary,
    }


def state(db):
    return {"db": db, "stats": stats(db), "logs": log_entries(db), "store": STORE, "today": today(), "maxUpload": MAX_UPLOAD, "storage": STORAGE_NAME,
            "life": {a["id"]: lifetime(db, a) for a in db["assets"] if a.get("status") == "Dead"},
            "nextIds": {"ASSET": next_product_id(db, "ASSET"), "COMPONENT": next_product_id(db, "COMPONENT")},
            "users": [public_user(u) for u in load_users()] if ACTOR.get("role") == "admin" else [],
            "activities": ACTIVITIES, "places": PLACES, "dayStart": DAY_START,
            "activityRequired": ACTIVITY_REQUIRED, "notPerformance": NOT_PERFORMANCE, "employeesFrom": employee_source_on(db)}


# ----------------------------------------------------------------- reports (shown in the app, exported to Excel)

REPORTS = [
    ("summary", "Inventory summary", "Products per type: total, working, not working, each status and value."),
    ("assets", "Asset register", "Every product with ID, serial, type, purchase details, location, assignment and status."),
    ("assignments", "Employee allocation", "Products currently with an employee, with department and location."),
    ("locations", "Products by location", "Each location (and Inventory): systems, products, working / not working and value."),
    ("maintenance", "Maintenance", "Repair cases: issue, vendor, cost, status and who logged / resolved them."),
    ("transactions", "Stock transactions", "Purchases, receipts, returns and adjustments with references."),
    ("movements", "Movement history", "Every add, assign, shift, return and trash move, newest first, with who did it."),
    ("stock", "Stock log", "All device logs together: movements, stock transactions and maintenance."),
    ("trash", "Dead stock", "Products in Trash: life span, cost, repairs and usage."),
    ("requests", "Product requests", "Staff requests and the admin decisions."),
    ("daily", "Daily activity", "Everyone's daily entries: date, person, time slot, hours, activity, place, details and issues."),
    ("complaints", "Complaints", "Every complaint: who gave it, type, details, status and the sort out date."),
    ("storage", "Storage (cupboards)", "Everything kept in cupboards: cupboard, shelf, box, name, quantity, remarks and product details."),
]
REPORT_NAMES = {k: t for k, t, _ in REPORTS}


def col(key, label, typ="text"):
    return {"key": key, "label": label, "type": typ}


def build_report(db, kind, qs=None):
    """One report as {name, title, description, columns, rows}; the same data feeds the screen and the Excel file."""
    qs = qs or {}
    assets = {a["id"]: a for a in db["assets"]}
    aname = lambda i: (assets.get(i) or {}).get("name", "")
    if kind == "summary":
        cols = [col("type", "Product type"), col("category", "Category"), col("total", "Total", "number"),
                col("working", "Working", "number"), col("notWorking", "Not working", "number")] + \
               [col(st, st, "number") for st in STATUSES] + [col("value", "Purchase value", "money")]
        rows = []
        for r_ in stats(db)["categorySummary"]:
            value = sum(num(a.get("purchaseCost")) for a in db["assets"] if a.get("category") == r_["category"])
            rows.append([r_["type"], r_["category"], r_["total"], r_["working"], r_["notWorking"]] +
                        [r_[st] for st in STATUSES] + [value])
    elif kind == "assets":
        cols = [col("id", "ID"), col("name", "Name"), col("ptype", "Product type"), col("category", "Category"),
                col("brand", "Brand"), col("model", "Model"), col("serial", "Serial"), col("status", "Status"),
                col("condition", "Condition"), col("location", "Location"), col("employee", "Employee"),
                col("dept", "Department"), col("purchaseDate", "Purchase date", "date"), col("cost", "Purchase cost", "money"),
                col("vendor", "Vendor"), col("invoice", "Invoice no."), col("invoiceFile", "Invoice file", "file"),
                col("photo", "Photo", "image"),
                col("warrantyYears", "Warranty (years)", "number"), col("warrantyState", "Warranty"), col("addedBy", "Added by"), col("approvedBy", "Approved by")]
        rows = [[a["id"], a.get("name"), cat_type(db, a.get("category")), a.get("category"), a.get("brand"), a.get("model"),
                 a.get("serial"), a.get("status"), a.get("condition"), a.get("location"), a.get("employee"), a.get("dept"),
                 a.get("purchaseDate"), num(a.get("purchaseCost")), a.get("vendor"), a.get("invoice"),
                 a.get("invoiceFile") or "", a.get("photo") or "", a.get("warrantyYears") or 0, warranty_state(a), a.get("addedBy"), a.get("approvedBy")]
                for a in reversed(db["assets"])]
    elif kind == "assignments":
        cols = [col("id", "Asset ID"), col("name", "Asset"), col("category", "Category"), col("employee", "Employee"),
                col("dept", "Department"), col("location", "Location"), col("assignedDate", "Assigned on", "date"),
                col("cost", "Value", "money")]
        rows = [[a["id"], a.get("name"), a.get("category"), a.get("employee"), a.get("dept"), a.get("location"),
                 a.get("assignedDate"), num(a.get("purchaseCost"))] for a in db["assets"] if a.get("employee")]
        rows.sort(key=lambda x: (x[3] or "", x[0]))
    elif kind == "locations":
        cols = [col("location", "Location"), col("systems", "Systems", "number"), col("products", "Products", "number"),
                col("assets", "Assets", "number"), col("components", "Components", "number"),
                col("withEmp", "With employees", "number"), col("working", "Working", "number"),
                col("notWorking", "Not working", "number"), col("value", "Value", "money")]
        rows = []
        for loc in [STORE] + db["labs"]:
            items = [a for a in db["assets"] if a.get("location") == loc and a.get("status") != "Dead"]
            rows.append([loc, sum(1 for x in db["systems"] if x.get("lab") == loc), len(items),
                         sum(1 for a in items if cat_type(db, a.get("category")) == "Asset"),
                         sum(1 for a in items if cat_type(db, a.get("category")) == "Component"),
                         sum(1 for a in items if a.get("employee")),
                         sum(1 for a in items if a.get("condition") != "Not Working"),
                         sum(1 for a in items if a.get("condition") == "Not Working"),
                         sum(num(a.get("purchaseCost")) for a in items)])
    elif kind == "maintenance":
        cols = [col("id", "Case"), col("assetId", "Asset ID"), col("asset", "Asset"), col("issue", "Issue"),
                col("date", "Date", "date"), col("vendor", "Vendor"), col("cost", "Cost", "money"), col("status", "Status"),
                col("resolution", "Resolution"), col("by", "Logged by"), col("resolvedBy", "Resolved by")]
        rows = [[m.get("id"), m.get("assetId"), aname(m.get("assetId")), m.get("issue"), m.get("date"), m.get("vendor"),
                 num(m.get("cost")), m.get("status"), m.get("resolution"), m.get("by"), m.get("resolvedBy")]
                for m in reversed(db["maintenance"])]
    elif kind == "transactions":
        cols = [col("date", "Date", "date"), col("type", "Type"), col("item", "Item"), col("quantity", "Quantity", "number"),
                col("reference", "Reference"), col("vendor", "Vendor"), col("notes", "Notes"), col("by", "By")]
        rows = [[t.get("date"), t.get("type"), t.get("item"), num(t.get("quantity")), t.get("reference"), t.get("vendor"),
                 t.get("notes"), t.get("by")] for t in sorted(db["transactions"], key=lambda t: t.get("date") or "", reverse=True)]
    elif kind == "movements":
        cols = [col("date", "Date", "date"), col("assetId", "Asset ID"), col("asset", "Asset"), col("action", "Action"),
                col("from", "From"), col("to", "To"), col("notes", "Notes"), col("by", "By")]
        ms = list(enumerate(db["movements"]))
        ms.sort(key=lambda x: (x[1].get("date") or "", x[0]), reverse=True)
        rows = [[m.get("date"), m.get("assetId"), aname(m.get("assetId")), m.get("action"), m.get("from"), m.get("to"),
                 m.get("notes"), m.get("by")] for _, m in ms]
    elif kind == "stock":
        g = lambda k: (qs.get(k) or [""])[0]
        logs = filter_logs(db, log_entries(db), g("q"), g("kind"), g("from"), g("to"), g("status"))
        cols = [col("date", "Date", "date"), col("event", "Event"), col("by", "By"), col("item", "Device / Item"),
                col("id", "Asset ID"), col("move", "From → To"), col("info", "Details"), col("status", "Current status")]
        rows = [[e["date"], e["event"], e.get("by", ""), aname(e.get("id")) or e.get("item", ""), e.get("id", ""), e["move"],
                 e["info"], (assets.get(e.get("id")) or {}).get("status", "")] for e in logs]
    elif kind == "trash":
        cols = [col("id", "ID"), col("name", "Product"), col("category", "Category"), col("purchaseDate", "Purchased", "date"),
                col("deadDate", "Dead on", "date"), col("aliveDays", "Alive (days)", "number"), col("alive", "Alive"),
                col("cost", "Purchase cost", "money"), col("repairs", "Repairs", "number"), col("repairCost", "Repair cost", "money"),
                col("totalCost", "Total cost", "money"), col("costPerMonth", "Cost per month", "money"),
                col("usagePct", "Usage", "pct"), col("employees", "Used by"), col("reason", "Reason"), col("deadBy", "Marked dead by")]
        dead = sorted([a for a in db["assets"] if a.get("status") == "Dead"], key=lambda a: a.get("deadDate") or "", reverse=True)
        rows = []
        for a in dead:
            lf = lifetime(db, a)
            rows.append([a["id"], a.get("name"), a.get("category"), a.get("purchaseDate"), a.get("deadDate"), lf["aliveDays"],
                         lf["alive"], lf["cost"], lf["repairs"], lf["repairCost"], lf["totalCost"], lf["costPerMonth"],
                         lf["usagePct"], ", ".join(lf["employees"]), a.get("deadReason"), a.get("deadBy")])
    elif kind == "requests":
        cols = [col("id", "Request"), col("kind", "Kind"), col("product", "Product"), col("category", "Category"),
                col("qty", "Quantity", "number"), col("requestedBy", "Requested by"), col("requestedOn", "Requested on", "date"),
                col("status", "Status"), col("decidedBy", "Decided by"), col("decidedOn", "Decided on", "date"),
                col("note", "Note"), col("result", "Product IDs")]
        rows = [[q.get("id"), "Bulk" if q.get("kind") == "bulk" else "Single", q.get("payload", {}).get("name"),
                 q.get("payload", {}).get("category"), num(q.get("payload", {}).get("quantity")) or 1, q.get("requestedBy"),
                 q.get("requestedOn"), q.get("status"), q.get("decidedBy"), q.get("decidedOn"), q.get("note"), q.get("result")]
                for q in reversed(db["requests"])]
    elif kind == "daily":
        cols = [col("date", "Date", "date"), col("person", "Person"), col("timeFrom", "From"), col("timeTo", "To"),
                col("hours", "Hours", "number"), col("activity", "Activity"), col("place", "Worked at"),
                col("details", "Details"), col("issue", "Issue faced"), col("issueText", "Issue details")]
        ents = sorted([e for e in db["dailyEntries"] if e["activity"] in ACTIVITIES + OLD_ACTIVITIES], key=lambda e: (e["date"], e.get("userName", ""), e["timeFrom"]), reverse=True)
        rows = [[e["date"], e.get("userName") or e["user"], e["timeFrom"], e["timeTo"], round(e.get("minutes", 0) / 60.0, 2),
                 e["activity"], e["place"], entry_details(e), e.get("issue", "No"), e.get("issueText", "")] for e in ents]
        rows += [[x["date"], x.get("userName") or x["user"], "", "", 0, x["declare"], "", "Declared by " + x.get("by", ""), "", ""]
                 for x in db["dayStatus"]]
        rows.sort(key=lambda r_: (r_[0], r_[1], r_[2]), reverse=True)
    elif kind == "complaints":
        cols = [col("id", "ID"), col("date", "Given on", "date"), col("employee", "Who gave complaint"), col("empId", "Employee ID"),
                col("raisedBy", "Raised by"), col("dept", "Department"), col("location", "Location"), col("type", "Type"), col("details", "Complaint details"),
                col("status", "Status"), col("sortDate", "Sort out date", "date"), col("solvedBy", "Solved by"), col("note", "Remarks"), col("by", "Created by")]
        rows = [[c.get(k["key"], "") for k in cols] for c in reversed(db["complaints"])]
    elif kind == "storage":
        cols = [col(k, l, "date" if k == "addedOn" else "text") for k, l in STORAGE_COLS]
        rows = storage_rows(db, (qs.get("cupboard") or [""])[0] or None)
    else:
        raise ApiError("Unknown report", 404)
    rows = [["" if v is None else v for v in row] for row in rows]
    return {"name": kind, "title": REPORT_NAMES[kind], "description": next(d for k, _, d in REPORTS if k == kind),
            "columns": cols, "rows": rows}


def report_list(db):
    return [{"name": k, "title": t, "description": d, "count": len(build_report(db, k)["rows"])} for k, t, d in REPORTS]


def xlsx_col(i):
    name = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        name = chr(65 + rem) + name
    return name


def xlsx_bytes(reports):
    """A real .xlsx workbook (one sheet per report) built with the standard library only."""
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="2"><numFmt numFmtId="164" formatCode="&quot;₹&quot;#,##0.00"/>'
              '<numFmt numFmtId="165" formatCode="0&quot;%&quot;"/></numFmts>'
              '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
              '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
              '<font><b/><sz val="14"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF2D79DF"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    style_of = {"money": 2, "number": 3, "pct": 4, "hours": 0}
    used, sheets = set(), []
    for rep in reports:
        title = re.sub(r"[\[\]:*?/\\]", " ", rep["title"])[:31] or "Sheet"
        base, n = title, 2
        while title.lower() in used:
            title = (base[:28] + " " + str(n)); n += 1
        used.add(title.lower())
        cols, rows = rep["columns"], rep["rows"]

        def cell(ref, v, typ, header=False):
            if header:
                return '<c r="%s" t="inlineStr" s="1"><is><t>%s</t></is></c>' % (ref, xml_escape(str(v)))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and typ in style_of:
                style = 0 if typ == "number" and v != int(v) else style_of[typ]  # 1.5 hours must not show as 2
                return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, repr(float(v)) if isinstance(v, float) else v)
            if v == "" or v is None:
                return ""
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
            return '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, xml_escape(text))
        xml_rows = ['<row r="1">' + "".join(cell(xlsx_col(i) + "1", c["label"], "", True) for i, c in enumerate(cols)) + "</row>"]
        for ri, row in enumerate(rows, start=2):
            xml_rows.append('<row r="%d">' % ri + "".join(cell(xlsx_col(i) + str(ri), v, cols[i]["type"]) for i, v in enumerate(row)) + "</row>")
        widths = []
        for i, c in enumerate(cols):
            w = max([len(c["label"])] + [len(str(r_[i])) for r_ in rows[:500]]) + 3
            widths.append('<col min="%d" max="%d" width="%d" customWidth="1"/>' % (i + 1, i + 1, min(max(w, 9), 60)))
        last = xlsx_col(max(len(cols) - 1, 0)) + str(max(len(rows) + 1, 1))
        sheets.append((title, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                       '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                       '</sheetView></sheetViews><cols>%s</cols><sheetData>%s</sheetData><autoFilter ref="A1:%s"/></worksheet>'
                       % ("".join(widths), "".join(xml_rows), last)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
                             for i in range(len(sheets))) + '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (xml_escape(t, {'"': "&quot;"}), i + 1, i + 1)
                             for i, (t, _) in enumerate(sheets)) + '</sheets><definedNames>'
                   + "".join('<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">\'%s\'!$A$1:$%s$%d</definedName>'
                             % (i, xml_escape(t).replace("'", "''"), xlsx_col(max(len(rep["columns"]) - 1, 0)), max(len(rep["rows"]) + 1, 1))
                             for i, ((t, _), rep) in enumerate(zip(sheets, reports))) + '</definedNames></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
                             for i in range(len(sheets)))
                   + '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (len(sheets) + 1)
                   + '</Relationships>')
        z.writestr("xl/styles.xml", styles)
        for i, (_, xml) in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), xml)
    return buf.getvalue()


def cell_text(v):
    return v.get("name", "") if isinstance(v, dict) else v


def filter_report(rep, qs):
    """Apply the Reports page filters: f_<column>=value, a date range (dcol, df, dt) and a search text (q)."""
    g = lambda k: (qs.get(k) or [""])[0]
    cols = rep["columns"]
    keep = []
    want = {c["key"]: g("f_" + c["key"]) for c in cols if g("f_" + c["key"])}
    dcol = next((i for i, c in enumerate(cols) if c["key"] == g("dcol")), None)
    df, dt, q = g("df"), g("dt"), g("q").strip().lower()
    for row in rep["rows"]:
        vals = {c["key"]: row[i] for i, c in enumerate(cols)}
        if any(str(cell_text(vals.get(k)) or "") != v for k, v in want.items()):
            continue
        if dcol is not None:
            d = str(row[dcol] or "")[:10]
            if (df and (not d or d < df)) or (dt and (not d or d > dt)):
                continue
        if q and not any(q in str(cell_text(v) or "").lower() for v in row):
            continue
        keep.append(row)
    return dict(rep, rows=keep)


def report_xlsx(db, name, qs):
    plain = lambda rep: dict(rep, rows=[[cell_text(v) for v in row] for row in rep["rows"]])
    if name == "all":
        reps = [plain(build_report(db, k)) for k, _, _ in REPORTS if k != "stock"]
        return "assetdesk-all-reports-%s.xlsx" % today(), xlsx_bytes(reps)
    if name == "storage":
        return storage_xlsx(db, qs)
    rep = plain(filter_report(build_report(db, name, qs), qs))
    return "assetdesk-%s-%s.xlsx" % (name, today()), xlsx_bytes([rep])


# ----------------------------------------------------------------- bulk delete (Settings > Delete data)

WIPE_SCOPES = {
    "employees": "All employees",
    "locations": "All locations",
    "products": "All products (assets and components)",
    "assets": "All assets",
    "components": "All components",
    "shiftlogs": "All shift logs",
    "all": "All data",
}


def remove_assets(db, keep):
    """Delete every product for which keep(a) is False, plus its systems links, repairs and shift logs."""
    gone = {a["id"] for a in db["assets"] if not keep(a)}
    db["assets"] = [a for a in db["assets"] if a["id"] not in gone]
    for sy in db["systems"]:
        sy["assetIds"] = [i for i in sy["assetIds"] if i not in gone]
    db["maintenance"] = [m for m in db["maintenance"] if m.get("assetId") not in gone]
    db["movements"] = [m for m in db["movements"] if m.get("assetId") not in gone]
    return len(gone)


def wipe(db, body):
    """Delete one or more kinds of data (multi-select). Requires the word "delete" as confirmation."""
    scopes = body.get("scopes") or ([body["scope"]] if body.get("scope") else [])
    scopes = [s(x) for x in scopes]
    if not scopes or any(x not in WIPE_SCOPES for x in scopes):
        raise ApiError("Choose what to delete")
    if s(body.get("confirm")).lower() != "delete":
        raise ApiError('Type "delete" to confirm')
    if "all" in scopes:
        return wipe_one(db, "all")
    # products first, so "locations"/"employees" messages count what is left
    order = ["products", "assets", "components", "shiftlogs", "employees", "locations"]
    return " · ".join(wipe_one(db, x) for x in order if x in scopes)


def wipe_one(db, scope):
    if scope == "employees":
        n = len(db["people"])
        for a in db["assets"]:
            if a.get("employee"):
                a.update(employee="", dept="", assignedDate="")
                derive_status(db, a)
        db["people"] = []
        return "Deleted %d employees; their products stay where they are, unassigned" % n
    if scope == "locations":
        n = len(db["labs"])
        for a in db["assets"]:
            if a.get("location") in db["labs"]:
                a["location"] = STORE
                derive_status(db, a)
        for p in db["people"]:
            p["location"] = ""
        db["labs"], db["systems"] = [], []
        return "Deleted %d locations; their products moved to Inventory" % n
    if scope == "products":
        n = remove_assets(db, lambda a: False)
        db["systems"] = []
        return "Deleted %d products" % n
    if scope == "assets":
        return "Deleted %d assets" % remove_assets(db, lambda a: cat_type(db, a.get("category")) != "Asset")
    if scope == "components":
        return "Deleted %d components" % remove_assets(db, lambda a: cat_type(db, a.get("category")) != "Component")
    if scope == "shiftlogs":
        n = len(db["movements"])
        db["movements"] = []
        return "Deleted %d shift logs" % n
    # all data: keep only the category list (it feeds the Product type dropdown)
    for k in ["people", "labs", "assets", "systems", "transactions", "maintenance", "movements", "requests"]:
        db[k] = []
    return "All data deleted (categories kept)"


# ----------------------------------------------------------------- API routing

def handle_api(method, parts, body, qs):
    """parts = path segments after /api. Returns (message, db_changed)."""
    db = load_db()
    _UNDO.clear()
    res, p = None, parts
    if method == "GET" and p == ["state"]:
        return state(db)

    if p[0] == "products":
        if method == "POST" and len(p) == 1:
            res = add_product(db, body) if ACTOR["role"] == "admin" else request_product(db, body, "single")
        elif method == "POST" and p == ["products", "bulk"]:
            res = add_products_bulk(db, body) if ACTOR["role"] == "admin" else request_product(db, body, "bulk")
        elif method == "POST" and p == ["products", "import"]:
            res = import_products(db, body)
        elif method == "POST" and len(p) == 3 and p[2] == "condition":
            res = set_condition(db, p[1], body)
        elif method == "POST" and len(p) == 3 and p[2] == "star":
            res = set_star(db, p[1], body)
        elif method == "PUT" and len(p) == 2:
            res = update_product(db, p[1], body)
        elif method == "DELETE" and len(p) == 2:
            res = delete_product(db, p[1])
    elif p[0] == "daily":
        if method == "POST" and p == ["daily"]:
            res = daily_add(db, body)
        elif method == "PUT" and len(p) == 2:
            res = daily_update(db, p[1], body)
        elif method == "DELETE" and len(p) == 2:
            res = daily_delete(db, p[1])
        elif method == "POST" and len(p) == 3 and p[2] == "solve":
            res = daily_solve(db, p[1])
        elif method == "POST" and p == ["daily", "declare"]:
            res = daily_declare(db, body)
    elif p[0] == "dropdowns" and len(p) == 2 and method == "PUT":
        if ACTOR["role"] != "admin":
            raise ApiError("Only an admin can change the dropdown values", 403)
        res = set_dropdown(db, p[1], body)
    elif p[0] == "dropdowns" and len(p) == 3 and p[2] == "add" and method == "POST":
        res = add_dropdown_value(db, p[1], body)
    elif p[0] == "storage":
        if method == "POST" and len(p) == 2 and p[1] in STORE_KINDS:
            res = storage_add(db, p[1], body)
        elif method == "POST" and p == ["storage", "import"]:
            res = import_storage(db, body)
            if res.get("dryRun"):  # only a check: the changed copy of the data is thrown away
                return dict(res, ok=True)
        elif method == "POST" and p == ["storage", "items"]:
            res = store_item_add(db, body)
        elif len(p) == 3 and p[1] == "items" and method == "PUT":
            res = store_item_update(db, p[2], body)
        elif len(p) == 3 and p[1] == "items" and method == "DELETE":
            res = store_item_delete(db, p[2])
        elif len(p) == 2 and method == "PUT":
            res = storage_rename(db, p[1], body)
        elif len(p) == 2 and method == "DELETE":
            if ACTOR["role"] != "admin":
                raise ApiError("Only an admin can delete cupboards, shelves or boxes", 403)
            res = storage_delete(db, p[1])
    elif p[0] == "requests" and len(p) == 3 and method == "POST":
        if p[2] in ("approve", "reject"):
            if ACTOR["role"] != "admin":
                raise ApiError("Only an admin can approve or reject requests", 403)
            res = decide_request(db, p[1], p[2] == "approve", body)
        elif p[2] == "cancel":
            req = next((x for x in db["requests"] if x["id"] == p[1]), None)
            if not req or req["status"] != "Pending":
                raise ApiError("Only a pending request can be cancelled")
            if req["requestedBy"] != actor() and ACTOR["role"] != "admin":
                raise ApiError("You can only cancel your own requests", 403)
            req.update(status="Cancelled", decidedBy=actor(), decidedOn=today())
            res = "Request %s cancelled" % p[1]
    elif p[0] == "complaints":
        if method == "POST" and len(p) == 1:
            res = complaint_add(db, body)
        elif method == "POST" and len(p) == 3 and p[2] == "status":
            c = find_complaint(db, p[1])
            st = s(body.get("status"))
            if st not in COMPLAINT_STATUSES:
                raise ApiError("Choose the status: " + ", ".join(COMPLAINT_STATUSES))
            day = check_date(body.get("sortDate"), "Sort out date", st == "Solved", future=st != "Solved")
            if day and day < c["date"]:
                raise ApiError("Sort out date cannot be before the complaint date (%s)" % c["date"])
            set_complaint_status(c, st, day, check_text(body.get("note"), "Remarks", 500))
            res = "%s is now %s" % (c["id"], st.lower())
        elif method == "PUT" and len(p) == 2:
            res = complaint_update(db, p[1], body)
        elif method == "DELETE" and len(p) == 2:
            if ACTOR["role"] != "admin":
                raise ApiError("Only an admin can delete complaints", 403)
            db["complaints"].remove(find_complaint(db, p[1]))
            res = "Complaint deleted"
    elif p == ["assign"] and method == "POST":
        res = assign(db, body)
    elif p == ["trash"] and method == "POST":
        res = trash_products(db, body)
    elif p[0] == "trash" and len(p) == 3 and p[2] == "restore" and method == "POST":
        if ACTOR["role"] != "admin":
            raise ApiError("Only an admin can restore products from Trash", 403)
        res = restore_product(db, p[1])
    elif p == ["move"] and method == "POST":
        res = move_many(db, body)
    elif p[0] == "transactions":
        if method == "POST" and len(p) == 1:
            db["transactions"].append(tx_from_body(body))
            res = "Transaction saved"
        elif method == "PUT" and len(p) == 2:
            i = tx_index(db, p[1])
            db["transactions"][i] = dict(tx_from_body(body), by=db["transactions"][i].get("by", ""), updatedBy=actor())
            res = "Transaction updated"
        elif method == "DELETE" and len(p) == 2:
            db["transactions"].pop(tx_index(db, p[1]))
            res = "Transaction deleted"
    elif p[0] == "maintenance":
        if method == "POST" and len(p) == 1:
            m = maint_from_body(db, body)
            m["id"] = next_maint_id(db)
            db["maintenance"].append(m)
            sync_repair(db, m["assetId"])
            res = "Maintenance case logged"
        elif method == "POST" and len(p) == 3 and p[2] == "resolve":
            m = find_maint(db, p[1])
            m["status"] = "Resolved"
            m["resolvedBy"] = actor()
            sync_repair(db, m["assetId"])
            res = "Maintenance marked resolved"
        elif method == "PUT" and len(p) == 2:
            m = find_maint(db, p[1])
            old = m["assetId"]
            m.update(maint_from_body(db, body))
            m["updatedBy"] = actor()
            if m["status"] == "Resolved" and not m.get("resolvedBy"):
                m["resolvedBy"] = actor()
            sync_repair(db, old)
            sync_repair(db, m["assetId"])
            res = "Maintenance updated"
        elif method == "DELETE" and len(p) == 2:
            m = find_maint(db, p[1])
            db["maintenance"] = [x for x in db["maintenance"] if x is not m]
            sync_repair(db, m["assetId"])
            res = "Maintenance record deleted"
    elif p[0] == "employees":
        if employee_source_on(db) and method == "POST" and len(p) == 1:
            raise ApiError("Employees come from the Daily Entry database: add them there")
        cur = find_person(db, pid=p[1]) if len(p) == 2 else None
        if cur and cur.get("src"):  # lives in the Daily Entry database; only the lab / room is kept here
            if method == "DELETE":
                raise ApiError("This employee comes from the Daily Entry database: remove them there")
            loc = s(body.get("location"))
            if loc and loc not in db["labs"]:
                raise ApiError("Unknown location")
            cur["location"] = loc
            res = "Employee updated"
        elif method == "POST" and len(p) == 1:
            np = person_from_body(db, dict(body, location=""))  # a new employee starts with no location
            if not np["id"]:
                raise ApiError("Employee ID is required")
            if find_person(db, pid=np["id"]):
                raise ApiError("Employee ID already exists")
            db["people"].append(np)
            res = "Employee added"
        elif method == "PUT" and len(p) == 2:
            cur = find_person(db, pid=p[1])
            if not cur:
                raise ApiError("Employee not found", 404)
            np = person_from_body(db, dict(body, id=cur["id"]), cur)
            for a in db["assets"]:
                if a.get("employee") == cur["name"]:
                    a["employee"], a["dept"] = np["name"], np["dept"]
            cur.update(np)
            res = "Employee updated"
        elif method == "DELETE" and len(p) == 2:
            cur = find_person(db, pid=p[1])
            if not cur:
                raise ApiError("Employee not found", 404)
            if any(a.get("employee") == cur["name"] for a in db["assets"]):
                raise ApiError("Reassign or return this employee’s assets first")
            db["people"] = [x for x in db["people"] if x is not cur]
            res = "Employee removed"
    elif p[0] == "locations":
        if method == "POST" and len(p) == 1:
            name = s(body.get("name"))
            check_text(name, "Location name", 60, True)
            if name.lower() == STORE.lower() or any(x.lower() == name.lower() for x in db["labs"]):
                raise ApiError("Location exists")
            db["labs"].append(name)
            res = "Location added"
        elif method == "PUT" and len(p) == 2:
            old, name = p[1], s(body.get("name"))
            if old not in db["labs"]:
                raise ApiError("Location not found", 404)
            check_text(name, "Location name", 60, True)
            if name.lower() == STORE.lower() or any(x.lower() == name.lower() and x != old for x in db["labs"]):
                raise ApiError("Location exists")
            db["labs"][db["labs"].index(old)] = name
            rename_location(db, old, name)
            res = "Location updated"
        elif method == "DELETE" and len(p) == 2:
            old = p[1]
            if old not in db["labs"]:
                raise ApiError("Location not found", 404)
            if any(x.get("location") == old for x in db["people"]):
                raise ApiError("Move employees out of this location first")
            if any(a.get("location") == old for a in db["assets"]):
                raise ApiError("Move the hardware out of this location before removing it")
            db["labs"].remove(old)
            db["systems"] = [x for x in db["systems"] if x.get("lab") != old]
            res = "Location removed"
    elif p[0] == "categories":
        if method == "POST" and len(p) == 1:
            name, typ = s(body.get("name")), ("Component" if body.get("type") == "Component" else "Asset")
            check_text(name, "Category name", 60, True)
            if any(c.lower() == name.lower() for c in db["categories"]):
                raise ApiError("Category already exists")
            db["categories"].append(name)
            db["catTypes"][name] = typ
            res = "Category added"
        elif method == "POST" and len(p) == 3 and p[2] == "toggle":
            c = p[1]
            if c not in db["categories"]:
                raise ApiError("Category not found", 404)
            db["catTypes"][c] = "Component" if cat_type(db, c) == "Asset" else "Asset"
            res = c + " is now a " + db["catTypes"][c].lower()
        elif method == "PUT" and len(p) == 2:
            old, name = p[1], s(body.get("name"))
            if old not in db["categories"]:
                raise ApiError("Category not found", 404)
            check_text(name, "Category name", 60, True)
            if any(c.lower() == name.lower() and c != old for c in db["categories"]):
                raise ApiError("Already exists")
            typ = cat_type(db, old)
            db["categories"][db["categories"].index(old)] = name
            db["catTypes"].pop(old, None)
            db["catTypes"][name] = typ
            for a in db["assets"]:
                if a.get("category") == old:
                    a["category"] = name
            res = "Category updated"
        elif method == "DELETE" and len(p) == 2:
            c = p[1]
            if any(a.get("category") == c for a in db["assets"]):
                raise ApiError("Cannot remove a category currently used by products")
            db["categories"] = [x for x in db["categories"] if x != c]
            db["catTypes"].pop(c, None)
            res = "Category removed"
    elif p[0] == "systems":
        if method == "POST" and len(p) == 1:
            loc, name, ids = system_from_body(db, body)
            nums = [int(x["id"][4:]) for x in db["systems"] if re.match(r"^SYS-\d+$", x.get("id", ""))]
            db["systems"].append({"id": "SYS-" + str(max([0] + nums) + 1).zfill(3), "lab": loc, "name": name, "assetIds": ids})
            res = "System added"
        elif method in ("PUT", "DELETE") and len(p) == 2:
            cur = next((x for x in db["systems"] if x["id"] == p[1]), None)
            if not cur:
                raise ApiError("System not found", 404)
            if method == "PUT":
                _, cur["name"], cur["assetIds"] = system_from_body(db, body, cur)
                res = "System updated"
            else:
                db["systems"] = [x for x in db["systems"] if x is not cur]
                res = "System deleted"
    elif p == ["restore"] and method == "POST":
        if not isinstance(body.get("assets"), list) or not isinstance(body.get("categories"), list):
            raise ApiError("Invalid backup file")
        db = body
        res = "Backup restored"
    elif p == ["wipe"] and method == "POST":
        res = wipe(db, body)
    elif p == ["reset"] and method == "POST":
        with open(DEMO_FILE, encoding="utf-8") as f:
            db = json.load(f)
        res = "Demo data restored"

    if res is None:
        raise ApiError("Not found", 404)
    if p[0] not in ("restore", "reset"):
        for k in ["movements", "transactions", "maintenance"]:
            for rec in db.get(k, []):
                if "by" not in rec:
                    rec["by"] = actor()
    try:
        save_db(db)
    except Exception:
        for undo in _UNDO:
            undo()
        raise
    if isinstance(res, dict):  # e.g. an import: message plus details
        return dict(res, ok=True, state=state(db))
    return {"ok": True, "message": res, "state": state(db)}


MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon",
        ".woff2": "font/woff2"}


class Handler(BaseHTTPRequestHandler):
    def secure_flag(self):
        # on https (Vercel) the login cookie is marked Secure
        return "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""

    def address(self):
        """Who is asking, to slow down password guessing. Vercel sets this header itself; elsewhere anybody could, so it is not used."""
        if ON_VERCEL:
            return (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return getattr(self, "client_address", ("",))[0]

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def send(self, code, data, ctype="application/json; charset=utf-8", extra=None):
        raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def cookie(self, name):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def route(self, method):
        url = urlparse(self.path)
        path = url.path
        qs = parse_qs(url.query)
        if path.startswith("/api/"):
            parts = [unquote(x) for x in path[5:].strip("/").split("/") if x]
            try:
                if not parts:
                    raise ApiError("Not found", 404)
                body = {}
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_UPLOAD * 2:
                    raise ApiError("Request too large", 413)
                if length:
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                with LOCK:
                    # ---- login / logout (no session needed)
                    if parts == ["login"] and method == "GET":
                        return self.send(200, {"ok": True, "daily": not OLD_LOGINS})
                    if parts == ["login"] and method == "POST":
                        u = check_login(body.get("username"), body.get("password"), self.address())
                        if not u:
                            raise ApiError("Wrong User ID or password", 401)
                        token = make_token(u)
                        return self.send(200, {"ok": True, "user": public_user(u)}, extra={
                            "Set-Cookie": "ad_session=%s; Path=/; HttpOnly; SameSite=Strict%s" % (token, self.secure_flag())})
                    token = self.cookie("ad_session")
                    if parts == ["logout"] and method == "POST":
                        return self.send(200, {"ok": True}, extra={"Set-Cookie": "ad_session=; Path=/; Max-Age=0; SameSite=Strict"})
                    me = user_for_token(token)
                    if not me:
                        raise ApiError("Please log in", 401)
                    staff_report = parts[0] == "reports" and len(parts) == 2 and parts[1].replace(".xlsx", "") in STAFF_REPORTS
                    if parts[0] in ADMIN_ONLY and me["role"] != "admin" and not staff_report:
                        raise ApiError("Only an admin can do that", 403)
                    if parts[0] == "employees" and me.get("lab"):
                        raise ApiError("Employees are managed in the Daily Entry app", 403)
                    if method == "DELETE" and parts[0] == "products" and me["role"] != "admin":
                        raise ApiError("Only an admin can delete products", 403)
                    ACTOR.update(name=me["name"], role=me["role"], username=me["username"], lab=bool(me.get("lab")))
                    if parts == ["me"]:
                        return self.send(200, {"ok": True, "user": public_user(me)})
                    if parts == ["uploads"] and method == "POST":
                        return self.send(200, save_upload(body))
                    if method == "GET" and parts[0] == "uploads" and len(parts) == 2:
                        raw = upload_file(parts[1])
                        return self.send(200, raw, UPLOAD_TYPES.get(os.path.splitext(parts[1])[1], "application/octet-stream"),
                                         {"Content-Disposition": "inline"})
                    if method == "GET" and parts[0] == "reports":
                        db_ = load_db()
                        if len(parts) == 1:
                            return self.send(200, {"ok": True, "reports": report_list(db_)})
                        if parts[1].endswith(".xlsx"):
                            name, data = report_xlsx(db_, parts[1][:-5], qs)
                            return self.send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                             {"Content-Disposition": 'attachment; filename="%s"' % name})
                        return self.send(200, dict(build_report(db_, parts[1], qs), ok=True))
                    out = more_get(parts, qs) if method == "GET" else exam_change(method, parts, body) if parts[0] == "exams" else None
                    if isinstance(out, tuple):  # (file name, bytes): a download
                        kind = os.path.splitext(out[0])[1].lower()
                        return self.send(200, out[1], EXAM_TYPES.get(kind, "application/octet-stream"),
                                         {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(out[0]), "X-Content-Type-Options": "nosniff"})
                    if out is not None:
                        return self.send(200, dict(out, ok=True))
                    if method == "GET" and parts == ["products", "template.xlsx"]:
                        return self.send(200, import_template(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                         {"Content-Disposition": 'attachment; filename="assetdesk-import-template.xlsx"'})
                    if method == "GET" and parts == ["storage", "template.xlsx"]:
                        return self.send(200, storage_template(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                         {"Content-Disposition": 'attachment; filename="assetdesk-shelf-import-template.xlsx"'})
                    if method == "GET" and parts == ["backup"]:
                        return self.send(200, json.dumps(load_db(), indent=2, ensure_ascii=False), "application/json; charset=utf-8",
                                         {"Content-Disposition": 'attachment; filename="assetdesk-backup.json"'})
                    out = handle_api(method, parts, body, qs)
                    st = out.get("state") if "state" in out else out
                    st["me"] = public_user(me)
                    return self.send(200, out)
            except ApiError as e:
                return self.send(e.code, {"ok": False, "error": e.message})
            except (ValueError, KeyError, TypeError) as e:
                return self.send(400, {"ok": False, "error": "Bad request: %s" % e})
            except OSError as e:
                traceback.print_exc()
                msg = ("The server could not save to its data folder (%s): %s" % (DATA_DIR, e.strerror or e))
                if ON_VERCEL and not USE_MONGO:
                    msg = ("Vercel cannot save files. Add MONGODB_URI in Vercel > Settings > Environment Variables, "
                           "then redeploy.")
                return self.send(500, {"ok": False, "error": msg})
            except MongoProblem as e:
                return self.send(500, {"ok": False, "error": str(e)})
            except Exception as e:  # never drop the connection without telling the user why
                if type(e).__module__.split(".")[0] in ("pymongo", "gridfs", "bson"):
                    traceback.print_exc()
                    return self.send(500, {"ok": False, "error": "MongoDB Atlas problem: %s. Check the connection string and "
                                           "password in MONGODB_URI (.env or Vercel settings) and that Atlas Network Access allows this computer "
                                           "(0.0.0.0/0 for Vercel)." %
                                           str(e).split(",")[0][:300]})
                traceback.print_exc()
                return self.send(500, {"ok": False, "error": "Server error: %s: %s" % (type(e).__name__, e)})
        if method != "GET":
            return self.send(405, {"error": "Method not allowed"})
        rel = "index.html" if path in ("/", "") else unquote(path.lstrip("/"))
        full = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
            return self.send(404, "Not found", "text/plain; charset=utf-8")
        with open(full, "rb") as f:
            self.send(200, f.read(), MIME.get(os.path.splitext(full)[1], "application/octet-stream"))

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")


def app(environ, start_response):
    """WSGI entry point (Vercel imports this through api/index.py). Runs the same Handler without a socket."""
    from email.message import Message
    from http import HTTPStatus
    h = Handler.__new__(Handler)
    method = environ.get("REQUEST_METHOD", "GET").upper()
    h.command = method
    h.path = (environ.get("PATH_INFO") or "/") + ("?" + environ["QUERY_STRING"] if environ.get("QUERY_STRING") else "")
    hdr = Message()
    for k, v in environ.items():
        if k.startswith("HTTP_"):
            hdr[k[5:].replace("_", "-").title()] = v
    for k in ("CONTENT_TYPE", "CONTENT_LENGTH"):
        if environ.get(k):
            hdr[k.replace("_", "-").title()] = environ[k]
    h.headers = hdr
    h.rfile = environ["wsgi.input"]
    out = {}

    def send(code, data, ctype="application/json; charset=utf-8", extra=None):
        raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data).encode("utf-8")
        headers = [("Content-Type", ctype), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store")]
        headers += list((extra or {}).items())
        out.update(code=code, headers=headers, raw=raw)

    h.send = send
    if method in ("GET", "POST", "PUT", "DELETE"):
        h.route(method)
    else:
        send(405, {"error": "Method not allowed"})
    code = out.get("code", 500)
    start_response("%d %s" % (code, HTTPStatus(code).phrase), out.get("headers", []))
    return [out.get("raw", b"")]


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8000
    if USE_MONGO:
        print("Connecting to MongoDB Atlas ...")
    try:
        with LOCK:
            save_db(load_db())  # create / upgrade the inventory (data/data.json or Atlas)
            signin = login_report()
            moved = copy_local_uploads_to_mongo()
    except MongoProblem as e:
        sys.exit(str(e))
    except Exception as e:
        if USE_MONGO and type(e).__module__.split(".")[0] in ("pymongo", "gridfs", "bson"):
            sys.exit("Cannot connect to MongoDB Atlas: %s\nCheck MONGODB_URI in .env (user, password) and Atlas > Network Access." % e)
        raise
    print("Data is stored in: " + (STORAGE_NAME + " (database '%s')" % mongo().name if USE_MONGO else os.path.abspath(DATA_DIR)))
    print(signin)
    if USE_MONGO and moved:
        print("Copied %d invoice file(s) from data/uploads into MongoDB Atlas" % moved)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = "http://localhost:%d" % port
    print("AssetDesk is running at " + url + "  (press Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
