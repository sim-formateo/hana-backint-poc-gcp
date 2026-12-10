#!/usr/bin/env python3
"""Genera el SQL del port del modelo de datos de SHINE (no es SHINE instalado).

Lee los .hdbdd del paquete HCO_DEMOCONTENT, traduce las entidades CDS a tablas
columnares, traduce las vistas CDS simples, crea las secuencias y prepara la carga
de los CSV reales del paquete (staging NVARCHAR + INSERT con conversiones).

Salidas: shine_port.sql y csv_limpios/*.csv
"""
import csv
import glob
import os
import re
import sys

BASE = "/tmp/shine_x/ti/objects/sap.hana.democontent.epm.data"
LOADS = "/tmp/shine_x/ti/objects/sap.hana.democontent.epm.data.loads"
OUT_SQL = "/tmp/port/shine_port.sql"
OUT_CSV = "/tmp/port/csv_limpios"
SCHEMA = "SAP_HANA_DEMO"
PKG = "sap.hana.democontent.epm.data"

# ---------- tipos CDS -> SQL ----------
def map_type(t):
    t = t.strip().rstrip(';').strip()
    t = re.sub(r'\s+null$', '', t, flags=re.I).strip()
    low = t.lower()
    m = re.match(r'^(?:hana\.)?(varchar|nvarchar|char|nchar)\s*\(\s*(\d+)\s*\)$', low)
    if m:
        return "NVARCHAR(%s)" % m.group(2)
    m = re.match(r'^string\s*\(\s*(\d+)\s*\)$', low)
    if m:
        return "NVARCHAR(%s)" % m.group(1)
    m = re.match(r'^decimal\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)$', low)
    if m:
        return "DECIMAL(%s,%s)" % (m.group(1), m.group(2))
    m = re.match(r'^binary\s*\(\s*(\d+)\s*\)$', low)
    if m:
        return "VARBINARY(%s)" % m.group(1)
    simple = {
        'integer': 'INTEGER', 'integer64': 'BIGINT', 'int': 'INTEGER',
        'double': 'DOUBLE', 'real': 'REAL', 'decimal': 'DECIMAL',
        'localdate': 'DATE', 'utctimestamp': 'TIMESTAMP', 'timestamp': 'TIMESTAMP',
        'boolean': 'BOOLEAN', 'largestring': 'NCLOB', 'largebinary': 'BLOB',
        'hana.st_point': 'NVARCHAR(200)', 'st_point': 'NVARCHAR(200)',
    }
    if low in simple:
        return simple[low]
    return None


# ---------- lectura de los .hdbdd ----------
def cuerpo(path):
    lines = open(path, encoding='utf-8', errors='replace').read().split('\n')
    # la primera y la ultima linea son metadatos del paquete
    return lines[1:-1]


tipos = {}     # nombre completo -> {'tipo': X} o {'campos': [(n, t)]}
entidades = {} # nombre completo -> {'campos': [(n, tipo, key, asoc)], 'tabla': bool}
vistas = []    # (nombre, fuente, [(expr, alias)])
contextos = []


def resolver(nombre, ctx_actual):
    """Resuelve un nombre de tipo relativo al contexto."""
    nombre = nombre.strip()
    if nombre in tipos or nombre in entidades:
        return nombre
    for c in reversed(ctx_actual):
        cand = '.'.join(c + [nombre])
        if cand in tipos or cand in entidades:
            return cand
    # buscar por sufijo (EPM.SDate cuando el contexto es MD)
    for k in list(tipos) + list(entidades):
        if k.endswith('.' + nombre) or k == nombre:
            return k
    return nombre


for path in sorted(glob.glob(os.path.join(BASE, 'hdbdd', '*'))):
    contextos.clear()   # cada archivo .hdbdd tiene su propio contexto raiz
    lines = cuerpo(path)
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s or s.startswith('//') or s.startswith('using ') or s.startswith('namespace '):
            i += 1
            continue
        m = re.match(r'^context\s+(\w+)\s*\{', s)
        if m:
            contextos.append([m.group(1)])
            i += 1
            continue
        if s == '};' and contextos:
            # los cuerpos de entidad, tipo y vista ya consumieron su propio cierre,
            # asi que cualquier '};' que llega aqui cierra un contexto
            contextos.pop()
            i += 1
            continue
        m = re.match(r'^type\s+(\w+)\s*:\s*(.+?);?\s*$', s, re.I)
        if m:
            tipos['.'.join(sum(contextos, []) + [m.group(1)])] = {'tipo': m.group(2)}
            i += 1
            continue
        m = re.match(r'^Type\s+(\w+)\s*\{', s, re.I)
        if m:
            nombre = '.'.join(sum(contextos, []) + [m.group(1)])
            campos = []
            i += 1
            while i < len(lines) and lines[i].strip() != '};':
                f = lines[i].strip()
                if f and not f.startswith('//') and not f.startswith('@'):
                    fm = re.match(r'^(?:key\s+)?(\w+)\s*:\s*(.+?);?\s*$', f, re.I)
                    if fm:
                        campos.append((fm.group(1), fm.group(2)))
                i += 1
            tipos[nombre] = {'campos': campos}
            i += 1
            continue
        m = re.match(r'^Entity\s+(\w+)\s*\{', s, re.I)
        if m:
            nombre = '.'.join(sum(contextos, []) + [m.group(1)])
            tabla = 'GLOBAL_TEMPORARY' not in '\n'.join(lines[max(0, i - 3):i])
            campos = []
            serie = False
            i += 1
            while i < len(lines) and lines[i].strip() != '};':
                f = lines[i].strip()
                if 'series(' in f:
                    serie = True
                if f and not f.startswith('//') and not f.startswith('@'):
                    fm = re.match(r'^(key\s+)?(\w+)\s*:\s*(.+?);?\s*$', f, re.I)
                    if fm:
                        campos.append((fm.group(2), fm.group(3), bool(fm.group(1))))
                i += 1
            entidades[nombre] = {'campos': campos, 'tabla': tabla, 'serie': serie}
            i += 1
            continue
        m = re.match(r'^define\s+view\s+(\w+)\s+as\s+SELECT\s+from\s+([\w.]+)\s*\{', s, re.I)
        if m:
            nombre = '.'.join(sum(contextos, []) + [m.group(1)])
            fuente = m.group(2)
            proj = []
            i += 1
            while i < len(lines) and lines[i].strip() != '};':
                f = lines[i].strip().rstrip(',;').strip()
                if f and not f.startswith('//'):
                    pm = re.match(r'^([\w.]+)(?:\s+as\s+"?([\w.]+)"?)?$', f)
                    if pm:
                        proj.append((pm.group(1), pm.group(2) or pm.group(1).split('.')[-1]))
                i += 1
            vistas.append((nombre, fuente, proj))
            i += 1
            continue
        i += 1


# ---------- aplanado de entidades a columnas fisicas ----------
def claves(nombre_ent, visto=None):
    visto = visto or set()
    if nombre_ent in visto or nombre_ent not in entidades:
        return []
    visto.add(nombre_ent)
    return [c[0] for c in entidades[nombre_ent]['campos'] if c[2]]


def tipo_sql(t, ctx, depth=0):
    """Tipo SQL de un tipo CDS, resolviendo alias (SDate -> LocalDate -> DATE)."""
    t = re.sub(r'\s+null$', '', str(t).strip().rstrip(';').strip(), flags=re.I)
    if depth > 6:
        return 'NVARCHAR(255)'
    nombre = resolver(t.split()[0], ctx)
    if nombre in tipos:
        info = tipos[nombre]
        if 'tipo' in info:
            return tipo_sql(info['tipo'], ctx, depth + 1)
        return 'NVARCHAR(255)'
    return map_type(t) or 'NVARCHAR(255)'


def tipo_sql_clave(destino, k, ctx):
    for (n, t, _k) in entidades.get(destino, {}).get('campos', []):
        if n == k:
            return tipo_sql(t, ctx)
    return 'NVARCHAR(255)'


def emitir(campos, prefijo, ctx, salida):
    """Convierte campos CDS en columnas fisicas: aplana estructuras y resuelve asociaciones
    gestionadas (las que no llevan ON) como columnas FK, igual que el paquete en sus CSV."""
    for item in campos:
        nombre, tipo = item[0], item[1]
        key = item[2] if len(item) > 2 else False
        col = prefijo + nombre
        if re.match(r'^Association', tipo, re.I):
            antes_de_to = tipo.split(' to ')[0] if ' to ' in tipo else tipo
            if '[' in antes_de_to or re.search(r'\bon\b', tipo, re.I):
                continue
            destino = resolver(tipo.split(' to ')[1].strip().split()[0], ctx)
            for k in claves(destino):
                salida.append((col + '.' + k, tipo_sql_clave(destino, k, ctx), False))
            continue
        nt = resolver(tipo.split()[0], ctx)
        if nt in tipos and 'campos' in tipos[nt]:
            emitir([(a, b, False) for (a, b) in tipos[nt]['campos']], col + '.', ctx, salida)
            continue
        salida.append((col, tipo_sql(tipo, ctx), key))


def nombre_tabla(ent):
    # MD.Addresses -> "MD.Addresses" dentro del esquema SAP_HANA_DEMO
    return ent


sql = []
sql.append("-- Port del modelo de datos de SHINE (NO es SHINE instalado).")
sql.append("-- Generado a partir del paquete HCO_DEMOCONTENT-1.205.0 (SAP-samples/hana-shine).")
sql.append("-- Queda fuera: asociaciones CDS (solo se conservan las columnas FK que el paquete trae en sus CSV),")
sql.append("-- procedimientos que dependen del repositorio, privilegios analiticos y la app web (xsjs/html/xsodata).")
sql.append("")
sql.append('DROP SCHEMA "%s" CASCADE;' % SCHEMA)
sql.append('CREATE SCHEMA "%s";' % SCHEMA)
sql.append("")

tablas = {}
for ent, info in sorted(entidades.items()):
    if info['serie']:
        continue
    cols = []
    emitir([(n, t, k) for (n, t, k) in info['campos']], '', [], cols)
    if not cols:
        continue
    pk = [c[0] for c in cols if c[2]]
    defs = []
    for (n, t, k) in cols:
        defs.append('  "%s" %s%s' % (n, t, ' NOT NULL' if n in pk else ''))
    if pk:
        defs.append('  PRIMARY KEY (%s)' % ', '.join('"%s"' % c for c in pk))
    sql.append('CREATE COLUMN TABLE "%s"."%s" (' % (SCHEMA, nombre_tabla(ent)))
    sql.append(',\n'.join(defs))
    sql.append(');')
    tablas[ent] = [(c[0], c[1]) for c in cols]
sql.append("")

# ---------- secuencias ----------
for path in sorted(glob.glob(os.path.join(BASE, 'hdbsequence', '*'))):
    txt = open(path, encoding='utf-8', errors='replace').read()
    m = re.search(r'schema=\s*"(\w+)";\s*start_with=\s*(\d+);\s*maxvalue=\s*(\d+);', txt, re.S)
    nombre = os.path.basename(path)
    if m:
        sql.append('CREATE SEQUENCE "%s"."%s" START WITH %s MAXVALUE %s;' % (m.group(1), nombre, int(m.group(2)), int(m.group(3))))
    else:
        m2 = re.search(r'start_with=\s*(\d+);', txt)
        if m2:
            sql.append('CREATE SEQUENCE "%s"."%s" START WITH %s;' % (SCHEMA, nombre, int(m2.group(1))))
sql.append("")

# ---------- vistas CDS simples ----------
vistas_ok, vistas_fuera = [], []
for (nombre, fuente, proj) in vistas:
    fte = resolver(fuente, [])
    if fte not in tablas:
        vistas_fuera.append((nombre, 'la tabla de origen no se genero'))
        continue
    exprs, fallo = [], None
    for (expr, alias) in proj:
        if expr in [c[0] for c in tablas[fte]]:
            exprs.append('  "%s" AS "%s"' % (expr, alias))
        else:
            fallo = 'usa la ruta %s, que depende de una asociacion' % expr
            break
    if fallo:
        vistas_fuera.append((nombre, fallo))
        continue
    sql.append('CREATE VIEW "%s"."%s" AS SELECT' % (SCHEMA, nombre))
    sql.append(',\n'.join(exprs))
    sql.append('  FROM "%s"."%s";' % (SCHEMA, fte))
    vistas_ok.append(nombre)
sql.append("")

# ---------- carga de CSV ----------
pares = []
for f in sorted(glob.glob(os.path.join(LOADS, 'hdbti', '*'))):
    txt = open(f, encoding='utf-8', errors='replace').read()
    for m in re.finditer(r'cdstable\s*=\s*"([^"]+)"\s*;\s*file\s*=\s*"([^"]+)"', txt, re.S):
        pares.append((m.group(1).split('::')[-1], m.group(2).split(':')[-1].split('/')[-1]))

os.makedirs(OUT_CSV, exist_ok=True)
META_TAIL = re.compile(r'0 0 1 0 1 0 1 2 0 35 [^\n]*$')
cargas = []
for (tabla_cds, csv_name) in sorted(pares):
    ent = tabla_cds
    src = os.path.join(LOADS, 'csv', csv_name.replace('.csv', ''))
    if not os.path.exists(src):
        continue
    if ent not in tablas:
        cargas.append((ent, csv_name, 'sin tabla generada'))
        continue
    raw = open(src, encoding='utf-8', errors='replace').read()
    raw = META_TAIL.sub('', raw)                    # metadatos al final del archivo
    first_nl = raw.find('\n')
    first = raw[:first_nl] if first_nl >= 0 else raw
    cut = first.rfind(' ', 0, first.find(','))
    header = first[cut + 1:]
    raw = header + '\n' + raw[first_nl + 1:]
    filas = list(csv.reader(raw.splitlines()))
    filas = [r for r in filas if any(x.strip() for x in r)]
    cols_ent = [c for (c, _t) in tablas[ent]]
    # El paquete declara header = false: si la primera fila no son nombres de columna,
    # se mapea por posicion contra las columnas de la entidad.
    coincide = sum(1 for x in filas[0] if x.strip() in cols_ent)
    if coincide >= 2:
        header = [h.strip() for h in filas[0]]
        filas = filas[1:]
    else:
        header = cols_ent
        if len(filas[0]) != len(cols_ent):
            print("AVISO %-22s csv=%d cols_ent=%d (mapeo por posicion)" % (ent, len(filas[0]), len(cols_ent)))
    limpio = os.path.join(OUT_CSV, csv_name)
    with open(limpio, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL)
        w.writerow(header)
        for r in filas:
            if len(r) != len(header):
                r = (r + [''] * len(header))[:len(header)]
            w.writerow(r)
    cargas.append((ent, csv_name, len(filas)))

    # INSERT directos: evita depender del manejo de comillas del IMPORT de HANA
    tipos_col = dict(tablas[ent])
    cols = [c for (c, _t) in tablas[ent]]

    def lit(valor, tipo):
        v = valor or ''
        if tipo.startswith(('NVARCHAR', 'NCLOB')):
            # se conserva el valor tal cual viene en el CSV (incluye espacios en blanco)
            if v == '':
                return 'NULL'
            return "'" + v.replace("'", "''") + "'"
        v = v.strip()
        if v == '':
            return 'NULL' 
        if tipo == 'DATE':
            return "TO_DATE('%s','YYYYMMDD')" % v.replace("'", "''")
        if tipo == 'TIMESTAMP':
            return "TO_TIMESTAMP('%s','YYYYMMDD')" % v.replace("'", "''")
        if tipo.startswith(('INTEGER', 'BIGINT', 'DECIMAL', 'DOUBLE', 'REAL')):
            return v
        return "'" + v.replace("'", "''") + "'"

    # HANA no admite VALUES con varias filas: un INSERT por fila.
    dest = 'INSERT INTO "%s"."%s" (%s) VALUES ' % (
        SCHEMA, ent, ', '.join('"%s"' % c for c in cols))
    for r in filas:
        fila = dict(zip(header, r))
        vals = ','.join(lit(fila.get(c, ''), tipos_col[c]) for c in cols)
        sql.append(dest + '(' + vals + ');')
    sql.append('')

os.makedirs(os.path.dirname(OUT_SQL), exist_ok=True)
open(OUT_SQL, 'w', encoding='utf-8').write('\n'.join(sql))

print("entidades:", len(entidades), "| tablas generadas:", len(tablas))
print("vistas traducidas:", len(vistas_ok), "| vistas fuera:", len(vistas_fuera))
for v in vistas_fuera[:10]:
    print("   fuera:", v[0], "-", v[1])
print("cargas preparadas:")
for c in cargas:
    print("   %-22s %-24s %s" % (c[0], c[1], c[2]))
print("secuencias:", sum(1 for l in sql if l.startswith('CREATE SEQUENCE')))
print("SQL:", OUT_SQL)
