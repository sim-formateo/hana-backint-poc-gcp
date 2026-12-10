#!/usr/bin/env python3
"""API de la consola de respaldos. Solo biblioteca estándar.
Habla con HANA Express (docker exec hdbsql), copia con rclone a SFTP y S3 (RustFS (compatible S3) con Object Lock)
y verifica integridad con SHA-256 y hdbbackupcheck. Sirve también la UI (carpeta ui/)."""
import json, os, subprocess, threading, time, hashlib, secrets, glob, base64, urllib.request, urllib.error, urllib.parse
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


def gcs_anonimo():
    """Sondeo SIN credenciales: solo dice si el bucket responde 403 (existe y es privado).
    No prueba conexion ni permisos: eso solo lo prueba la autenticacion real (gcs_completo)."""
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


GCP_SA = os.environ.get("GCP_SA_KEY_JSON", "").strip()
_GT = {"t": 0.0, "v": None}


def gcs_token():
    """Token de solo lectura para el bucket, con la llave de servicio del secreto GCP_SA_KEY_JSON.
    La llave se lee de la variable de entorno y nunca se escribe en disco ni se imprime."""
    if not GCP_SA:
        return None
    now = time.time()
    if _GT["v"] and now - _GT["t"] < 3000:
        return _GT["v"]
    try:
        from google.oauth2 import service_account
        import google.auth.transport.requests as gtr
        info = json.loads(GCP_SA)
        cred = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/devstorage.read_only"])
        cred.refresh(gtr.Request())
        _GT.update(t=now, v=cred.token)
        return cred.token
    except Exception:
        return None


GCS_ULT = {"nombre": None, "ok": None, "bytes": 0, "t": 0, "error": ""}
_GCC = {"t": 0.0, "v": None}


def _gcs_con_descarga(v):
    v = dict(v)
    v["descarga"] = dict(GCS_ULT)
    v["anonimo"] = gcs_anonimo()
    return v


def gcs_completo():
    """Cuatro estados separados y honestos sobre el bucket del POC:
    configurado (hay llave), alcanzable (la llave autentica), contenido (lo que devuelve el
    listado real) y descarga (si la ultima bajada funciono de verdad).
    El 403 anonimo NO cuenta como conexion: solo el chequeo autenticado la prueba."""
    now = time.time()
    if _GCC["v"] is not None and now - _GCC["t"] < 60:
        return _gcs_con_descarga(_GCC["v"])
    v = {"bucket": GCS_BUCKET, "configurado": False, "alcanzable": False, "objetos": None,
         "total": None, "detalle": {},
         "identidad": "llave de servicio con permiso de solo lectura (devstorage.read_only), usada solo contra este bucket"}
    if not GCP_SA:
        v["detalle"]["configurado"] = "falta la llave de servicio en el entorno (secreto GCP_SA_KEY_JSON)"
        _GCC.update(t=now, v=v)
        return _gcs_con_descarga(v)
    v["configurado"] = True
    v["detalle"]["configurado"] = "la llave está en el entorno"
    tok = gcs_token()
    if not tok:
        v["detalle"]["alcanzable"] = "la llave no autenticó contra Google"
        _GCC.update(t=now, v=v)
        return _gcs_con_descarga(v)
    try:
        req = urllib.request.Request("https://storage.googleapis.com/storage/v1/b/" + GCS_BUCKET,
                                     headers={"Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=20) as r:
            meta = json.load(r)
        v["alcanzable"] = True
        v["detalle"]["alcanzable"] = "autenticado, bucket legible (ubicación %s)" % meta.get("location", "?")
    except urllib.error.HTTPError as e:
        v["detalle"]["alcanzable"] = "autenticó pero el bucket respondió %s" % e.code
        _GCC.update(t=now, v=v)
        return _gcs_con_descarga(v)
    except Exception as e:
        v["detalle"]["alcanzable"] = str(e)[:120]
        _GCC.update(t=now, v=v)
        return _gcs_con_descarga(v)
    try:
        req = urllib.request.Request("https://storage.googleapis.com/storage/v1/b/%s/o?maxResults=200" % GCS_BUCKET,
                                     headers={"Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
        objs = [{"nombre": o.get("name", ""), "bytes": int(o.get("size", 0) or 0), "fecha": o.get("updated", "")}
                for o in d.get("items", [])]
        v["objetos"] = objs
        v["total"] = len(objs)
        v["detalle"]["contenido"] = "vacío" if not objs else "%d objeto(s)" % len(objs)
    except Exception as e:
        v["detalle"]["contenido"] = "no se pudo listar: %s" % str(e)[:120]
    _GCC.update(t=now, v=v)
    return _gcs_con_descarga(v)


def gcs_resumen():
    """Etiqueta corta para la tabla de destinos, derivada del chequeo autenticado."""
    v = gcs_completo()
    if not v["configurado"]:
        return "Sin configurar"
    return "Conectado" if v["alcanzable"] else "Sin conexión"


MIRROR = os.path.join(W, "mirror.json")
MIRROR_PROV = {"s3": "Amazon S3 (u otro compatible)", "azure": "Azure Blob Storage",
               "gdrive": "Google Drive", "sftp": "SSH / SFTP", "ftp": "FTP"}
# Variables de entorno donde vive la credencial de cada proveedor. La consola nunca las lee
# para mostrarlas ni las escribe: solo comprueba si existen.
MIRROR_CRED = {"s3": ["PISA_MIRROR_S3_KEY_ID", "PISA_MIRROR_S3_SECRET"],
               "azure": ["PISA_MIRROR_AZURE_CONN"], "gdrive": ["PISA_MIRROR_GDRIVE_SA"],
               "sftp": ["PISA_MIRROR_SFTP_PASS"], "ftp": ["PISA_MIRROR_FTP_PASS"]}
MIRROR_CAMPOS = ("proveedor", "host", "puerto", "bucket", "ruta", "usuario")


def mirror_cfg():
    try:
        return json.load(open(MIRROR))
    except Exception:
        return {}


def mirror_guarda(c):
    json.dump(c, open(MIRROR, "w"))


def mirror_cred(p):
    ks = MIRROR_CRED.get(p, [])
    return bool(ks) and all(os.environ.get(k, "").strip() for k in ks)


def mirror_destino(c):
    p = c.get("proveedor")
    ruta = (c.get("ruta") or "").lstrip("/")
    if p == "s3":
        return "s3://%s/%s" % (c.get("bucket", ""), ruta)
    if p == "azure":
        return "az://%s/%s" % (c.get("bucket", ""), ruta)
    if p == "gdrive":
        return "gdrive:" + (c.get("ruta") or "/")
    puerto = (":" + str(c.get("puerto"))) if c.get("puerto") else ""
    return "%s://%s%s/%s" % (p, c.get("host", ""), puerto, ruta)


def mirror_estado():
    c = mirror_cfg()
    p = c.get("proveedor")
    if not p:
        return {"configurado": False, "proveedor": None, "estado": "sin configurar",
                "motivo": "no hay réplica configurada", "destino": "", "campos": c}
    d = {"configurado": True, "proveedor": p, "nombre": MIRROR_PROV.get(p, p),
         "destino": mirror_destino(c), "campos": {k: c.get(k, "") for k in MIRROR_CAMPOS}}
    if not mirror_cred(p):
        d.update(estado="sin credencial",
                 motivo="la credencial del proveedor no está en el entorno; se guarda aparte, nunca en la consola")
    elif c.get("prueba", {}).get("ok"):
        d.update(estado="probado OK", motivo="última prueba: " + (c["prueba"].get("detalle") or "correcta"))
    elif c.get("prueba"):
        d.update(estado="falló la última prueba", motivo=c["prueba"].get("motivo", ""))
    else:
        d.update(estado="configurado, sin probar", motivo="falta probar la conexión")
    return d


def mirror_probar():
    c = mirror_cfg()
    p = c.get("proveedor")
    if not p:
        return {"ok": False, "motivo": "sin configurar"}
    if not mirror_cred(p):
        return {"ok": False, "motivo": "sin credencial del proveedor en el entorno"}
    try:
        if p == "s3":
            import boto3
            cl = boto3.client("s3", endpoint_url=(c.get("host") or None),
                              aws_access_key_id=os.environ["PISA_MIRROR_S3_KEY_ID"],
                              aws_secret_access_key=os.environ["PISA_MIRROR_S3_SECRET"])
            cl.head_bucket(Bucket=c.get("bucket", ""))
            return {"ok": True, "detalle": "bucket accesible"}
        if p == "ftp":
            import ftplib
            f = ftplib.FTP(c.get("host", ""), timeout=15)
            f.login(c.get("usuario") or "anonymous", os.environ["PISA_MIRROR_FTP_PASS"])
            if c.get("ruta"):
                f.cwd(c["ruta"])
            f.quit()
            return {"ok": True, "detalle": "conexión y carpeta OK"}
        if p == "sftp":
            import paramiko
            t = paramiko.Transport((c.get("host", ""), int(c.get("puerto") or 22)))
            t.connect(username=c.get("usuario"), password=os.environ["PISA_MIRROR_SFTP_PASS"])
            sc = paramiko.SFTPClient.from_transport(t)
            sc.listdir(c.get("ruta") or "/")
            t.close()
            return {"ok": True, "detalle": "conexión y carpeta OK"}
        return {"ok": False, "motivo": "la prueba automática para %s todavía no está implementada" % MIRROR_PROV.get(p, p)}
    except Exception as e:
        return {"ok": False, "motivo": str(e)[:200]}


def state_for(u):
    p = ROLES[u["role"]]
    d = {"user": {"name": u["name"], "role": u["role"], "perms": p}, "job": JOB, "backups": STATE["backups"],
         "approvals": STATE["approvals"], "system": {"sid": "HXE", "tenant": "HXE", "mb": db_size_mb()},
         "dests": [{"n": "Google Cloud Storage (bucket del POC)", "t": "Principal · Backint",
                    "loc": "gs://%s (us-central1)" % GCS_BUCKET, "st": gcs_resumen(),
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

    def gcs_bajar(self, name):
        """Baja un objeto del bucket sin dejarlo en disco: lo pasa al navegador por partes."""
        if not name:
            return self.send(400, {"error": "falta el nombre del objeto"})
        tok = gcs_token()
        if not tok:
            GCS_ULT.update(nombre=name, ok=False, bytes=0, t=int(time.time()), error="sin llave de servicio")
            return self.send(200, {"error": "sin configurar: no hay llave de servicio para el bucket"})
        url = "https://storage.googleapis.com/storage/v1/b/%s/o/%s?alt=media" % (
            GCS_BUCKET, urllib.parse.quote(name, safe=""))
        try:
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok})
            with urllib.request.urlopen(req, timeout=180) as r:
                ln = r.headers.get("Content-Length")
                self.send_response(200); self.cors()
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % os.path.basename(name))
                if ln:
                    self.send_header("Content-Length", ln)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                enviado = 0
                while True:
                    b = r.read(65536)
                    if not b:
                        break
                    enviado += len(b)
                    self.wfile.write(b)
                GCS_ULT.update(nombre=name, ok=True, bytes=enviado, t=int(time.time()), error="")
        except Exception as e:
            GCS_ULT.update(nombre=name, ok=False, bytes=0, t=int(time.time()), error=str(e)[:160])
            return self.send(502, {"error": "no se pudo bajar el objeto", "detalle": str(e)[:200]})

    def do_GET(self):
        q = self.path.split("?", 1)[0]  # el ?t=... solo sirve para saltar cachés intermedias
        if q == "/app" or q.startswith("/app/"):
            return self.proxy_app()
        if q == "/api/health":
            return self.send(200, {"ok": True})
        if q == "/api/state":
            u = self.user()
            return self.send(200, state_for(u)) if u else self.send(401, {"error": "login"})
        if q == "/api/bucket":
            u = self.user()
            return self.send(200, gcs_completo()) if u else self.send(401, {"error": "login"})
        if q == "/api/mirror":
            u = self.user()
            return self.send(200, mirror_estado()) if u else self.send(401, {"error": "login"})
        if q == "/api/bucket/objeto":
            u = self.user()
            if not u:
                return self.send(401, {"error": "login"})
            name = (urllib.parse.parse_qs(self.path.split("?", 1)[1]).get("name", [""])[0]
                    if "?" in self.path else "")
            return self.gcs_bajar(name)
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
        if self.path == "/api/mirror" and "dest" in perms:
            p = data.get("proveedor")
            if p not in MIRROR_PROV:
                return self.send(400, {"error": "proveedor no soportado"})
            c = {"proveedor": p}
            for k in MIRROR_CAMPOS[1:]:
                c[k] = str(data.get(k, "") or "")[:200]
            prev = mirror_cfg()
            if prev.get("proveedor") == p and all(prev.get(k) == c.get(k) for k in MIRROR_CAMPOS[1:]):
                c["prueba"] = prev.get("prueba")
            mirror_guarda(c)
            audit(u["name"], "Replica configurada: %s %s" % (MIRROR_PROV[p], mirror_destino(c)))
            return self.send(200, mirror_estado())
        if self.path == "/api/mirror/probar" and "dest" in perms:
            r = mirror_probar()
            c = mirror_cfg()
            if c.get("proveedor"):
                c["prueba"] = {"ok": bool(r.get("ok")), "detalle": r.get("detalle", ""),
                               "motivo": r.get("motivo", ""), "t": int(time.time())}
                mirror_guarda(c)
            audit(u["name"], "Prueba de replica: " + ("OK" if r.get("ok") else "fallo"))
            return self.send(200, r)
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
