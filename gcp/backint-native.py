#!/usr/bin/env python3
"""Run and verify a full tenant Backint backup on a configured Compute Engine VM."""
import argparse
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid

METADATA = 'http://metadata.google.internal/computeMetadata/v1'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def request(url, headers):
    with DIRECT.open(urllib.request.Request(url, headers=headers), timeout=15) as r:
        return json.load(r)


def objects(bucket, prefix):
    token = request(METADATA + '/instance/service-accounts/default/token',
                    {'Metadata-Flavor': 'Google'})['access_token']
    result, page = {}, None
    while True:
        args = {'prefix': prefix, 'fields': 'nextPageToken,items(name,size,generation,timeCreated,crc32c)'}
        if page:
            args['pageToken'] = page
        url = 'https://storage.googleapis.com/storage/v1/b/' + bucket + '/o?' + urllib.parse.urlencode(args)
        body = request(url, {'Authorization': 'Bearer ' + token})
        for item in body.get('items', []):
            result[item['name']] = item
        page = body.get('nextPageToken')
        if not page:
            return result


def run_sql(hdbsql, key, sql):
    p = subprocess.run([hdbsql, '-U', key, '-a', '-x', sql], universal_newlines=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode or p.stderr.strip() or re.search(r'(?im)^\s*\*\s*-?\d+\s*:', p.stdout):
        raise RuntimeError(f'hdbsql RC={p.returncode}: {(p.stderr or p.stdout).strip()}')
    return p.stdout


def parse_rows(output, tag, columns):
    for line in output.splitlines():
        line = line.strip().strip(chr(34) + chr(39))
        if line.startswith(tag + '|'):
            row = line.split('|')
            if len(row) != columns + 1:
                raise RuntimeError('Fila de catálogo con formato inesperado')
            yield tuple(row[1:])


def correlate(files, changed):
    matched = {}
    for path, external in files:
        filename = pathlib.PurePosixPath(path).name
        candidates = []
        for obj in changed.values():
            parts = obj['name'].split('/')
            basename = parts[-1][:-4] if parts[-1].endswith('.bak') else parts[-1]
            if (filename in parts or filename == basename or
                    (external and external != '?' and external == basename)):
                candidates.append(obj)
        if len(candidates) != 1:
            raise RuntimeError(f'Objeto ausente o ambiguo para el archivo de catálogo {filename}')
        obj = candidates[0]
        if int(obj['size']) <= 0 or obj['name'] in matched:
            raise RuntimeError(f'Objeto vacío o repetido: {obj["name"]}')
        matched[obj['name']] = obj
    if not matched:
        raise RuntimeError('El catálogo no identificó archivos Backint para esta copia')
    return list(matched.values())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hdbsql', default='hdbsql')
    p.add_argument('--system-key', required=True, help='clave hdbuserstore para SYSTEMDB')
    p.add_argument('--tenant-key', required=True, help='clave hdbuserstore para el tenant')
    p.add_argument('--tenant', required=True)
    p.add_argument('--bucket', required=True)
    p.add_argument('--prefix', required=True, help='prefijo configurado para esta instancia, sin gs://')
    p.add_argument('--parameters', required=True, help='archivo JSON activo para el respaldo de datos')
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='solo verifica conexiones y listado')
    mode.add_argument('--execute', action='store_true', help='lanza una copia completa')
    a = p.parse_args()
    if not re.fullmatch(r'[A-Z][A-Z0-9]{0,31}', a.tenant) or a.tenant == 'SYSTEMDB':
        p.error('se requiere el nombre exacto del tenant de pruebas')
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]', a.bucket):
        p.error('nombre de bucket inválido')
    if not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', a.prefix):
        p.error('prefijo inválido')
    for key, expected in [(a.system_key, 'SYSTEMDB'), (a.tenant_key, a.tenant)]:
        output = run_sql(a.hdbsql, key, "SELECT 'DB|' || DATABASE_NAME FROM SYS.M_DATABASE")
        if list(parse_rows(output, 'DB', 1)) != [(expected,)]:
            raise RuntimeError(f'La conexión no apunta a {expected}; no se lanzó respaldo')
    parameters = pathlib.Path(a.parameters)
    if not parameters.is_absolute():
        p.error('--parameters requiere una ruta absoluta')
    config = json.loads(parameters.read_text())
    if ('service_account_key' in config or config.get('bucket') != a.bucket or
            config.get('folder_prefix') != a.prefix):
        raise RuntimeError('El JSON no coincide con bucket/prefijo o declara una llave')
    if a.execute:
        result = run_sql(a.hdbsql, a.tenant_key,
                         "SELECT DISTINCT 'CFG|' || VALUE FROM SYS.M_INIFILE_CONTENTS "
                         "WHERE FILE_NAME='global.ini' AND SECTION='backup' "
                         "AND KEY='data_backup_parameter_file' AND LAYER_NAME <> 'DEFAULT' "
                         "AND VALUE IS NOT NULL AND VALUE <> ''")
        if list(parse_rows(result, 'CFG', 1)) != [(str(parameters),)]:
            raise RuntimeError('El catálogo no confirmó un único valor de parámetros; no se lanzó respaldo')
    before = objects(a.bucket, a.prefix + '/')
    print(f'Listado autenticado: {len(before)} objetos bajo gs://{a.bucket}/{a.prefix}/', flush=True)
    if a.check:
        return
    name = 'POC_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S') + '_' + uuid.uuid4().hex[:8]
    print(f'Solicitando backup BACKINT de {a.tenant}: {name}', flush=True)
    print(run_sql(a.hdbsql, a.system_key, f"BACKUP DATA FOR {a.tenant} USING BACKINT ('{name}')").strip())
    sql = ("SELECT 'FILE|' || TO_NVARCHAR(c.BACKUP_ID) || '|' || c.STATE_NAME || '|' || "
           "f.DESTINATION_PATH || '|' || COALESCE(f.EXTERNAL_BACKUP_ID,'') "
           "FROM SYS.M_BACKUP_CATALOG c JOIN SYS.M_BACKUP_CATALOG_FILES f ON c.BACKUP_ID=f.BACKUP_ID "
           f"WHERE LOWER(f.DESTINATION_TYPE_NAME)='backint' AND c.BACKUP_ID IN ("
           "SELECT named.BACKUP_ID FROM SYS.M_BACKUP_CATALOG_FILES named "
           f"WHERE LOCATE(named.DESTINATION_PATH,'{name}_') > 0)")
    records = list(parse_rows(run_sql(a.hdbsql, a.tenant_key, sql), 'FILE', 4))
    states = {(r[0], r[1].lower()) for r in records}
    if len(states) != 1 or next(iter(states))[1] != 'successful':
        raise RuntimeError(f'El catálogo no confirmó esta copia como exitosa; estados: {states}')
    backup_id = next(iter(states))[0]
    after = objects(a.bucket, a.prefix + '/')
    changed = {name: o for name, o in after.items()
               if before.get(name, {}).get('generation') != o['generation']}
    result = correlate(list(dict.fromkeys((r[2], r[3]) for r in records)), changed)
    print(json.dumps({'tenant': a.tenant, 'backup_id': backup_id, 'state': 'successful',
                      'bucket': a.bucket, 'backup_name': name, 'objects': result, 'bytes_total': sum(int(o['size']) for o in result),
                      'download_verified': False, 'restore_verified': False}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        sys.exit(f'RESPALDO NO VERIFICADO: {exc}')
