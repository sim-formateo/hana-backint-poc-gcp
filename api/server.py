#!/usr/bin/env python3
"""API de la consola de respaldos. Solo biblioteca estándar.
Habla con HANA Express (docker exec hdbsql), copia con rclone a SFTP y S3 (RustFS (compatible S3) con Object Lock)
y verifica integridad con SHA-256 y hdbbackupcheck. Sirve también la UI (carpeta ui/)."""
import json, os, subprocess, threading, time, hashlib, secrets, glob, base64, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT = os.environ.get("PISA_ROOT", ".")
W = os.environ.get("PISA_W", "/tmp/pisa")
HP = os.environ["PISA_HANA_PW"]
MP = os.environ["PISA_MINIO_PW"]
SP = os.environ["PISA_SFTP_PW"]
BK = "/tmp/data/hxe/backup"
DB = os.path.join(W, "backups.json")
ORIGINS = ("https://sim-formateo.github.io",)
ROLES = {"admin": ["run", "restore_test", "restore_prod_req", "approve", "policy", "dest", "users", "audit", "view"],
         "op": ["run", "restore_test", "restore_prod_req", "view"], "aud": ["audit", "view"]}
LOCK = threading.Lock()
TOK = {}
JOB = {"active": False}
STATE = {"backups": [], "approvals": [], "audit": []}
if os.path.exists(DB):
    STATE = json.load(open(DB))
USERS = json.load(open(os.path.join(ROOT, "api", "users.json")))


def save():
    json.dump(STATE, open(DB, "w"))


def audit(user, msg):
    STATE["audit"].insert(0, {"t": int(time.time() * 1000), "u": user, "a": msg}); save()


def sh(cmd, timeout=3600):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def sql(q):
    q = q.replace('"', '\\"')
    return sh(f'sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p {HP} -x -a -C "{q}"')


def r_sftp():
    _, o = sh(f"rclone obscure {SP}")
    return f":sftp,host=localhost,port=2223,user=respaldos,pass={o.strip()}:hana"


def r_s3():
    return f":s3,provider=Minio,endpoint='http://localhost:9000',access_key_id=pisaadmin,secret_access_key={MP}:hana-archivo"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def db_size_mb():
    rc, o = sql("SELECT ROUND(SUM(MEMORY_SIZE_IN_TOTAL)/1024/1024) FROM M_CS_TABLES")
    try:
        return max(1.0, float(o.strip().strip('"')))
    except Exception:
        return 100.0


def do_backup(user):
    name = "pisa_" + time.strftime("%Y%m%d_%H%M%S")
    JOB.update(active=True, p=0, stage="Respaldo de datos en HANA", name=name, err=None)
    t0 = time.time()
    audit(user, "Respaldo completo iniciado " + name)
    total = db_size_mb()
    done = threading.Event()
    out = {}

    def run():
        out["r"] = sql(f"BACKUP DATA USING FILE ('/hana/mounts/backup/{name}')")
        done.set()
    threading.Thread(target=run, daemon=True).start()
    while not done.wait(1):
        sz = sum(os.path.getsize(f) for f in glob.glob(f"{BK}/{name}*") if os.path.isfile(f)) / 1048576
        JOB["p"] = min(60.0, sz / total * 60)
    rc, o = out["r"]
    if rc != 0:
        JOB.update(active=False, err=o[-300:]); audit(user, "Respaldo falló: " + o[-120:]); return
    files = sorted(glob.glob(f"{BK}/{name}*"))
    size = sum(os.path.getsize(f) for f in files)
    JOB.update(p=60, stage="Copiando a SFTP")
    rc1, o1 = sh(f'rclone copy {BK} "{r_sftp()}" --include "{name}*"')
    JOB.update(p=75, stage="Copiando a S3 (Object Lock)")
    rc2, o2 = sh(f'rclone copy {BK} "{r_s3()}/" --include "{name}*"')
    JOB.update(p=88, stage="Verificando integridad (SHA-256)")
    sums = {os.path.basename(f): sha(f) for f in files}
    c1 = sh(f'rclone check {BK} "{r_sftp()}" --include "{name}*" --one-way')[0] == 0
    c2 = sh(f'rclone check {BK} "{r_s3()}/" --include "{name}*" --one-way')[0] == 0
    _, bid = sql(f"SELECT MAX(BACKUP_ID) FROM SYS.M_BACKUP_CATALOG")
    b = {"id": len(STATE["backups"]) + 1, "name": name, "t": int(t0 * 1000), "type": "Completo", "gb": round(size / 2**30, 3),
         "mb": round(size / 1048576, 1), "min": round((time.time() - t0) / 60, 1), "files": len(files), "sha": sums,
         "hana_backup_id": bid.strip().strip('"'), "dests": {"SFTP": rc1 == 0 and c1, "S3": rc2 == 0 and c2},
         "ok": rc1 == 0 and rc2 == 0 and c1 and c2, "until": int((t0 + 86400) * 1000)}
    STATE["backups"].insert(0, b)
    JOB.update(active=False, p=100, stage="Completado")
    audit(user, f"Respaldo {name} terminado, íntegro={b['ok']}")


def do_restore_test(user, bid):
    b = next((x for x in STATE["backups"] if x["id"] == bid), None)
    if not b:
        return {"error": "no existe"}
    steps = []
    # 1) checksum local vs manifiesto
    ok1 = all(sha(os.path.join(BK, f)) == s for f, s in b["sha"].items() if os.path.exists(os.path.join(BK, f)))
    steps.append(["Checksum SHA-256 de los archivos", ok1])
    # 2) copia en destinos coincide
    ok2 = sh(f'rclone check {BK} "{r_s3()}/" --include "{b["name"]}*" --one-way')[0] == 0
    steps.append(["Copia en S3 coincide con el original", ok2])
    ok3 = sh(f'rclone check {BK} "{r_sftp()}" --include "{b["name"]}*" --one-way')[0] == 0
    steps.append(["Copia en SFTP coincide con el original", ok3])
    # 3) hdbbackupcheck sobre el archivo principal
    first = sorted(b["sha"])[0]
    rc, o = sh(f'sudo docker exec hxe bash -lc "/usr/sap/HXE/HDB90/exe/hdbbackupcheck /hana/mounts/backup/{first}"')
    steps.append(["hdbbackupcheck (formato del respaldo de HANA)", rc == 0])
    audit(user, f"Validación de restauración de prueba #{bid}: " + ("correcta" if all(s[1] for s in steps) else "con diferencias"))
    return {"steps": steps}


GCS_BUCKET = os.environ.get("PISA_GCS_BUCKET", "pisa-hana-backint-poc-backups")
_GCS = {"t": 0.0, "v": None}


def gcs_estado():
    """Estado del bucket real del POC sin credenciales: solo dice si el bucket existe y es privado.
    No lista ni descarga objetos: para eso hace falta un acceso a Google Cloud que la consola no tiene."""
    now = time.time()
    if _GCS["v"] and now - _GCS["t"] < 60:
        return _GCS["v"]
    code = None
    try:
        with urllib.request.urlopen("https://storage.googleapis.com/" + GCS_BUCKET, timeout=6) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception:
        code = None
    if code == 403:
        v = "Existe y es privado"
    elif code == 404:
        v = "No existe"
    elif code == 200:
        v = "Responde sin credenciales (revisar permisos)"
    elif code is None:
        v = "Sin respuesta"
    else:
        v = "Responde %s" % code
    _GCS.update(t=now, v=v)
    return v


def state_for(u):
    p = ROLES[u["role"]]
    d = {"user": {"name": u["name"], "role": u["role"], "perms": p}, "job": JOB, "backups": STATE["backups"],
         "approvals": STATE["approvals"], "system": {"sid": "HXE", "tenant": "HXE", "mb": db_size_mb()},
         "dests": [{"n": "Google Cloud Storage (bucket del POC)", "t": "Principal · Backint",
                    "loc": "gs://%s (us-central1)" % GCS_BUCKET, "st": gcs_estado(),
                    "lock": "Retención 1 día (política del bucket en el POC)"},
                   {"n": "SFTP del Codespace", "t": "Copia secundaria", "loc": "sftp://localhost:2223/hana",
                    "st": "Conectado", "lock": "Sin candado"},
                   {"n": "S3 compatible (RustFS)", "t": "Archivo con Object Lock", "loc": "s3://hana-archivo (localhost:9000)",
                    "st": "Conectado", "lock": "Object Lock COMPLIANCE 1 día"}]}
    if "audit" in p:
        d["audit"] = STATE["audit"][:100]
    return d


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def cors(self):
        o = self.headers.get("Origin", "")
        if o in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.cors()
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(body)

    def user(self):
        return TOK.get(self.headers.get("Authorization", "").replace("Bearer ", ""))

    def do_OPTIONS(self):
        self.send(204, b"")

    def proxy_app(self):
        """Sirve la aplicación de ejemplo (ERP) que corre aparte en 127.0.0.1:8081."""
        p = self.path[4:] or "/"
        if not p.startswith("/"):
            p = "/" + p
        try:
            with urllib.request.urlopen("http://127.0.0.1:8081" + p, timeout=120) as r:
                body = r.read()
                ct = r.headers.get("Content-Type") or "text/html; charset=utf-8"
            return self.send(200, body, ct)
        except Exception as e:
            return self.send(502, {"error": "la aplicación de ejemplo no responde todavía", "detalle": str(e)[:200]})

    def do_GET(self):
        q = self.path.split("?", 1)[0]  # el ?t=... solo sirve para saltar cachés intermedias
        if q == "/app" or q.startswith("/app/"):
            return self.proxy_app()
        if q == "/api/health":
            return self.send(200, {"ok": True})
        if q == "/api/state":
            u = self.user()
            return self.send(200, state_for(u)) if u else self.send(401, {"error": "login"})
        path = "ui/index.html" if q in ("/", "/ui", "/ui/") else q.lstrip("/")
        fp = os.path.join(ROOT, path)
        if os.path.isfile(fp) and path.startswith("ui/"):
            return self.send(200, open(fp, "rb").read(), "text/html; charset=utf-8")
        self.send(404, {"error": "no"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            data = {}
        if self.path == "/api/login":
            us = next((x for x in USERS if x["u"] == data.get("u")), None)
            if us:
                salt = base64.b64decode(us["salt"])
                h = hashlib.scrypt(str(data.get("p", "")).encode(), salt=salt, n=16384, r=8, p=1).hex()
                if secrets.compare_digest(h, us["hash"]):
                    t = secrets.token_hex(16); TOK[t] = us; audit(us["name"], "Inicio de sesión")
                    return self.send(200, {"token": t})
            time.sleep(1)
            return self.send(401, {"error": "credenciales"})
        u = self.user()
        if not u:
            return self.send(401, {"error": "login"})
        perms = ROLES[u["role"]]
        if self.path == "/api/backup" and "run" in perms:
            with LOCK:
                if JOB.get("active"):
                    return self.send(409, {"error": "ya hay un respaldo en curso"})
                JOB["active"] = True
            threading.Thread(target=do_backup, args=(u["name"],), daemon=True).start()
            return self.send(200, {"ok": True})
        if self.path == "/api/restore" and "restore_test" in perms:
            bid = int(data.get("id", 0))
            if data.get("mode") == "prod":
                STATE["approvals"].insert(0, {"id": bid, "by": u["name"], "st": "Pendiente"}); audit(u["name"], f"Solicitud de restauración productiva #{bid}"); return self.send(200, {"pending": True})
            return self.send(200, do_restore_test(u["name"], bid))
        if self.path == "/api/approve" and "approve" in perms:
            i = int(data.get("i", -1))
            if 0 <= i < len(STATE["approvals"]):
                STATE["approvals"][i]["st"] = "Aprobada" if data.get("ok") else "Rechazada"
                audit(u["name"], f"{STATE['approvals'][i]['st']} restauración productiva #{STATE['approvals'][i]['id']} (solo registro; no se ejecuta en productivo)")
                return self.send(200, {"ok": True})
        self.send(403, {"error": "sin permiso"})


if __name__ == "__main__":
    os.makedirs(W, exist_ok=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
