#!/usr/bin/env bash
# Diagnóstico para intentar la instalación real de SHINE (delivery unit HCO_DEMOCONTENT)
# en el ambiente del hub. No instala nada: solo reporta qué hay y con cuánto se cuenta.
# Uso: bash diagnostico-shine.sh
set -uo pipefail
PW=$(cat /workspaces/.pisa/hana.pw 2>/dev/null)
HDB="/usr/sap/HXE/HDB90/exe/hdbsql"
q() { sudo docker exec hxe "$HDB" -i 90 -d HXE -u SYSTEM -p "$PW" -x -a -C "$1" 2>&1 | tail -6; }

echo "=== 1. máquina y contenedor"
nproc; free -g | head -2; df -h / /tmp 2>/dev/null | tail -3
sudo docker inspect hxe --format 'Memory={{.HostConfig.Memory}} NanoCpus={{.HostConfig.NanoCpus}} Image={{.Config.Image}}' 2>/dev/null

echo "=== 2. herramientas de SAP presentes"
for t in hdbalm hdbsetup hdblcm SAPCAR hdbnsutil hdbxsengine; do
  p=$(command -v $t 2>/dev/null || sudo docker exec hxe sh -c "command -v $t" 2>/dev/null)
  echo "$t -> ${p:-NO}"
done
echo "-- dentro del contenedor, búsqueda amplia:"
sudo docker exec hxe sh -c 'ls /usr/sap/HXE/HDB90/exe | grep -iE "^(hdbalm|hdbsetup|hdblcm|SAPCAR|hdbxsengine)" ; echo "install dir:"; ls -d /hana/shared/HXE/HDB90/install 2>/dev/null || echo "sin /hana/shared/HXE/HDB90/install"' 2>&1 | tail -12
sudo docker exec hxe sh -c 'ls /usr/sap/HXE/HDB90/exe | wc -l' 2>&1 | tail -1

echo "=== 3. servicios y versión de HANA"
q 'SELECT VERSION FROM "PUBLIC"."M_DATABASE"'
q 'SELECT SERVICE_NAME, ACTIVE_STATUS FROM "PUBLIC"."M_SERVICES"'

echo "=== 4. memoria real que usa HANA"
q 'SELECT HOST, ROUND(TOTAL_MEMORY_USED_SIZE/1024/1024/1024,2) AS GB_USADOS FROM "PUBLIC"."M_HOST_RESOURCE_UTILIZATION"'
q 'SELECT ROUND(SUM(TOTAL_MEMORY_SIZE)/1024/1024/1024,2) AS GB_LIMITE FROM "PUBLIC"."M_SERVICE_MEMORY"'

echo "=== 5. repositorio XS y esquema del port"
q 'SELECT COUNT(*) AS ESQUEMAS FROM "PUBLIC"."SCHEMAS" WHERE SCHEMA_NAME IN ('"'"'_SYS_REPO'"'"','"'"'SAP_HANA_DEMO'"'"','"'"'SAP_HANA_XS'"'"')'
q 'SELECT SCHEMA_NAME FROM "PUBLIC"."SCHEMAS" WHERE SCHEMA_NAME LIKE '"'"'%XS%'"'"' OR SCHEMA_NAME LIKE '"'"'%DEMO%'"'"' ORDER BY 1'
q 'SELECT COUNT(*) FROM "SAP_HANA_DEMO"."SO.Header"'

echo "=== 6. paquete del DU"
ls -la /tmp/shine.tgz 2>/dev/null || echo "el paquete no está en /tmp/shine.tgz; bajarlo con curl -L -o /tmp/shine.tgz https://github.com/SAP-archive/hana-shine/releases/download/v2.5.0/HCO_DEMOCONTENT-1.205.0.tgz"
