#!/usr/bin/env python3
"""Aplicación DEMO tipo ERP (partidas contables, materiales, pedidos) que lee de una base HANA real.
Demo sobre datos restaurados. No es SAP S/4HANA."""
import os, subprocess, html, http.server, urllib.parse, csv, io
HP = os.environ["PISA_HANA_PW"]
DBS = {"HXE": "Origen (HXE)", "HXR": "Restaurada (HXR)"}
PORT = int(os.environ.get("APP_PORT", "8081"))

def q(db, sql):
    cmd = ["sudo", "docker", "exec", "hxe", "/usr/sap/HXE/HDB90/exe/hdbsql", "-i", "90", "-d", db, "-u", "SYSTEM", "-p", HP,
           "-x", "-a", "-C", "-j", sql]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None, (r.stdout + r.stderr)[-300:]
    rows = []
    for l in r.stdout.strip().splitlines():
        if not l.strip():
            continue
        rows.append([c.strip() for c in next(csv.reader(io.StringIO(l)))])
    return rows, None

def table(head, rows):
    return "<table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>" + "".join(
        "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


SHINE_TABLES = [
                "Conversions.T006", "Conversions.T006A", "Conversions.TCURC", "Conversions.TCURF",
                "Conversions.TCURN", "Conversions.TCURR", "Conversions.TCURT", "Conversions.TCURV",
                "Conversions.TCURW", "Conversions.TCURX", "EPM.MapKeys", "JobsDemo.Details",
                "JobsDemo.RuntimeSchedules", "MD.Addresses", "MD.BusinessPartner", "MD.Employees",
                "MD.Products", "MD.productLog", "PO.Header", "PO.Item",
                "SO.Filter", "SO.Header", "SO.Item", "User.Details",
                "Util.Attachments", "Util.Constants", "Util.DataGenerationTime", "Util.Messages",
                "Util.Notes", "Util.SSCOOKIE", "Util.Texts"
]
SHINE_VIEWS = ["PO.ItemView", "Util.AttachementsView", "Util.NotesView"]

def shine_block():
    """Datos reales del port del modelo de datos de SHINE, consultados en HXE."""
    qs = " UNION ALL ".join(
        f"SELECT '{t}' AS T, COUNT(*) AS N FROM SAP_HANA_DEMO.\"{t}\" " for t in SHINE_TABLES + SHINE_VIEWS)
    cnt, err = q("HXE", qs)
    if err:
        return ("<div class=card><b>El port del modelo de datos de SHINE no está disponible en esta base</b>"
                f"<pre>{html.escape(err)}</pre></div>")
    total = sum(int(n) for t, n in cnt if t in SHINE_TABLES)
    out = [f'<div class=shine><b>Port del modelo de datos de SHINE (no es SHINE instalado).</b> '
           f'Tablas y vistas creadas en el esquema SAP_HANA_DEMO de HXE a partir de los .hdbdd y los CSV del paquete '
           f'HCO_DEMOCONTENT-1.205.0. El motor XS y la app web de SHINE no forman parte de este port.</div>',
           f'<div class=tiles><div class=card><div class=k>Tablas + vistas</div><div class=v>{len(SHINE_TABLES)} + {len(SHINE_VIEWS)}</div></div>'
           f'<div class=card><div class=k>Filas en las tablas</div><div class=v>{total:,}</div></div>'
           f'<div class=card><div class=k>Pedidos de venta (SO.Header)</div><div class=v>{dict((a,int(b)) for a,b in cnt).get("SO.Header",0):,}</div></div>'
           f'<div class=card><div class=k>Posiciones (SO.Item)</div><div class=v>{dict((a,int(b)) for a,b in cnt).get("SO.Item",0):,}</div></div></div>']
    r, e = q("HXE", 'SELECT H."SALESORDERID", P."COMPANYNAME", H."CURRENCY", H."GROSSAMOUNT", TO_VARCHAR(H."HISTORY.CREATEDAT") '
                    'FROM SAP_HANA_DEMO."SO.Header" H LEFT JOIN SAP_HANA_DEMO."MD.BusinessPartner" P '
                    'ON P."PARTNERID" = H."PARTNER.PARTNERID" ORDER BY H."GROSSAMOUNT" DESC, H."SALESORDERID" LIMIT 10')
    out.append("<div class=card><h3>10 pedidos de venta de mayor importe (datos reales del paquete)</h3>"
               + table(["Pedido", "Cliente", "Mon.", "Importe bruto", "Creado"], r or []) + "</div>")
    r, e = q("HXE", 'SELECT "SALESORDERID", "SALESORDERITEM", "PRODUCT.PRODUCTID", "QUANTITY", "QUANTITYUNIT", "NETAMOUNT" '
                    'FROM SAP_HANA_DEMO."SO.Item" ORDER BY "NETAMOUNT" DESC, "SALESORDERID" LIMIT 10')
    out.append("<div class=card><h3>10 posiciones de pedido de mayor importe neto</h3>"
               + table(["Pedido", "Pos.", "Producto", "Cantidad", "UM", "Importe neto"], r or []) + "</div>")
    r, e = q("HXE", 'SELECT "PRODUCTID", "CATEGORY", "PRICE", "CURRENCY", "QUANTITYUNIT" '
                    'FROM SAP_HANA_DEMO."MD.Products" ORDER BY "PRICE" DESC, "PRODUCTID" LIMIT 10')
    out.append("<div class=card><h3>10 productos de mayor precio</h3>"
               + table(["Producto", "Categoría", "Precio", "Mon.", "UM"], r or []) + "</div>")
    r, e = q("HXE", 'SELECT "PARTNERID", "COMPANYNAME", "CURRENCY", TO_VARCHAR("HISTORY.CREATEDAT") '
                    'FROM SAP_HANA_DEMO."MD.BusinessPartner" ORDER BY "PARTNERID" LIMIT 10')
    out.append("<div class=card><h3>10 socios de negocio</h3>"
               + table(["Socio", "Razón social", "Mon.", "Alta"], r or []) + "</div>")
    out.append("<div class=card><h3>Filas por tabla y por vista</h3>" + table(["Tabla", "Filas"], [[a, f"{int(b):,}"] for a, b in cnt]) + "</div>")
    return "".join(out)

def page(db, tab):
    out = []
    if tab == "shine":
        body = shine_block()
        sel = "".join(f'<option value="{k}" {"selected" if k==db else ""}>{v}</option>' for k, v in DBS.items())
        tabs = "".join(f'<a class="{"on" if t==tab else ""}" href="?db={db}&tab={t}">{n}</a>' for t, n in [("fi", "Partidas contables"), ("mm", "Materiales"), ("sd", "Pedidos"), ("shine", "SHINE (port de datos)")])
        return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Aplicación de ejemplo</title>
<style>body{{margin:0;font:14px/1.4 Arial,sans-serif;background:#f5f6f7;color:#32363a}}header{{background:#1d2d3e;color:#fff;padding:12px 20px;display:flex;gap:16px;align-items:center}}
.bn{{background:#fff3cd;color:#664d03;padding:8px 20px;border-bottom:1px solid #e0c36a}}main{{padding:16px 20px}}.tiles{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#fff;border:1px solid #d9d9d9;border-radius:8px;padding:12px 16px;margin:0 0 12px}}.tiles .card{{flex:1;min-width:180px}}.k{{color:#6a6d70;font-size:12px}}.v{{font-size:22px}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #eee}}th{{background:#f0f0f0}}h3{{margin:0 0 8px}}
nav a{{display:inline-block;padding:8px 14px;color:#0a6ed1;text-decoration:none}}nav a.on{{border-bottom:3px solid #0a6ed1;font-weight:bold}}select{{padding:4px}}
.shine{{background:#e8f0fe;color:#0b3d91;padding:10px 14px;border:1px solid #9db8e8;border-radius:8px;margin:0 0 12px}}</style>
<header><b>Aplicación de ejemplo · Finanzas, Materiales y Ventas</b><form style="margin-left:auto" method=get><input type=hidden name=tab value="{tab}">Base: <select name=db onchange="this.form.submit()">{sel}</select></form></header>
<div class=bn><b>Aplicación de ejemplo: demo sobre la base de origen.</b> No es SAP S/4HANA.</div>
<main><nav>{tabs}</nav>{body}</main>"""
    kp, err = q(db, "SELECT (SELECT COUNT(*) FROM SAPHANADB.ACDOCA),(SELECT COUNT(*) FROM SAPHANADB.MSEG),(SELECT COUNT(*) FROM SAPHANADB.VBAP) FROM DUMMY")
    if err:
        body = f"<div class=card><b>No se pudo leer la base {db}</b><pre>{html.escape(err)}</pre></div>"
    else:
        a, m, v = kp[0]
        out.append(f"<div class=tiles><div class=card><div class=k>Base consultada</div><div class=v>{db}</div></div>"
                   f"<div class=card><div class=k>Partidas (ACDOCA)</div><div class=v>{int(a):,}</div></div>"
                   f"<div class=card><div class=k>Mov. material (MSEG)</div><div class=v>{int(m):,}</div></div>"
                   f"<div class=card><div class=k>Pos. de pedido (VBAP)</div><div class=v>{int(v):,}</div></div></div>")
        if tab == "fi":
            r, e = q(db, "SELECT BUKRS, GJAHR, COUNT(*), ROUND(SUM(HSL),2) FROM SAPHANADB.ACDOCA GROUP BY BUKRS, GJAHR ORDER BY 1,2")
            out.append("<div class=card><h3>Saldo por sociedad y ejercicio (MXN)</h3>" + table(["Sociedad", "Ejercicio", "Partidas", "Importe"], r) + "</div>")
            r, e = q(db, "SELECT BELNR, BUKRS, GJAHR, RACCT, TO_VARCHAR(BUDAT), HSL, RHCUR FROM SAPHANADB.ACDOCA ORDER BY HSL DESC, BELNR ASC LIMIT 10")
            out.append("<div class=card><h3>10 partidas de mayor importe</h3>" + table(["Doc.", "Soc.", "Ejerc.", "Cuenta", "Fecha", "Importe", "Mon."], r) + "</div>")
        elif tab == "mm":
            r, e = q(db, "SELECT WERKS, BWART, COUNT(*), SUM(MENGE) FROM SAPHANADB.MSEG GROUP BY WERKS, BWART ORDER BY 1,2")
            out.append("<div class=card><h3>Movimientos de material por centro (101 entrada, 261 consumo)</h3>" + table(["Centro", "Clase mov.", "Movimientos", "Cantidad"], r) + "</div>")
            r, e = q(db, "SELECT MATNR, COUNT(*), SUM(MENGE) FROM SAPHANADB.MSEG GROUP BY MATNR ORDER BY 3 DESC, MATNR ASC LIMIT 10")
            out.append("<div class=card><h3>10 materiales con más movimiento</h3>" + table(["Material", "Movimientos", "Cantidad"], r) + "</div>")
        else:
            r, e = q(db, "SELECT VBELN, COUNT(*), ROUND(SUM(NETWR),2) FROM SAPHANADB.VBAP GROUP BY VBELN ORDER BY 3 DESC, VBELN ASC LIMIT 10")
            out.append("<div class=card><h3>10 pedidos de mayor valor neto</h3>" + table(["Pedido", "Posiciones", "Valor neto (MXN)"], r) + "</div>")
            r, e = q(db, "SELECT COUNT(DISTINCT VBELN), ROUND(SUM(NETWR),2), ROUND(AVG(NETWR),2) FROM SAPHANADB.VBAP")
            out.append("<div class=card><h3>Totales</h3>" + table(["Pedidos", "Valor neto total", "Valor promedio por posición"], r) + "</div>")
        if tab == "shine":
            out = [shine_block()]
        body = "".join(out)
    sel = "".join(f'<option value="{k}" {"selected" if k==db else ""}>{v}</option>' for k, v in DBS.items())
    tabs = "".join(f'<a class="{"on" if t==tab else ""}" href="?db={db}&tab={t}">{n}</a>' for t, n in [("fi", "Partidas contables"), ("mm", "Materiales"), ("sd", "Pedidos"), ("shine", "SHINE (port de datos)")])
    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Aplicación de ejemplo</title>
<style>body{{margin:0;font:14px/1.4 Arial,sans-serif;background:#f5f6f7;color:#32363a}}header{{background:#1d2d3e;color:#fff;padding:12px 20px;display:flex;gap:16px;align-items:center}}
.shine{{background:#e8f0fe;color:#0b3d91;padding:10px 14px;border:1px solid #9db8e8;border-radius:8px;margin:0 0 12px}}
.bn{{background:#fff3cd;color:#664d03;padding:8px 20px;border-bottom:1px solid #e0c36a}}main{{padding:16px 20px}}.tiles{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#fff;border:1px solid #d9d9d9;border-radius:8px;padding:12px 16px;margin:0 0 12px}}.tiles .card{{flex:1;min-width:180px}}.k{{color:#6a6d70;font-size:12px}}.v{{font-size:22px}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #eee}}th{{background:#f0f0f0}}h3{{margin:0 0 8px}}
nav a{{display:inline-block;padding:8px 14px;color:#0a6ed1;text-decoration:none}}nav a.on{{border-bottom:3px solid #0a6ed1;font-weight:bold}}select{{padding:4px}}</style>
<header><b>Aplicación de ejemplo · Finanzas, Materiales y Ventas</b><form style="margin-left:auto" method=get><input type=hidden name=tab value="{tab}">Base: <select name=db onchange="this.form.submit()">{sel}</select></form></header>
<div class=bn><b>Aplicación de ejemplo: {"demo sobre datos restaurados" if db=="HXR" else "demo sobre la base de origen"}. No es SAP S/4HANA.</b> Lee las tablas SAPHANADB.ACDOCA, MSEG y VBAP de la base seleccionada en HANA Express.</div>
<main><nav>{tabs}</nav>{body}</main>"""

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = urllib.parse.parse_qs(u.query)
        if u.path != "/":
            self.send_response(404); self.end_headers(); return
        db = p.get("db", ["HXE"])[0]; db = db if db in DBS else "HXE"
        tab = p.get("tab", ["fi"])[0]
        b = page(db, tab).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass

http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
