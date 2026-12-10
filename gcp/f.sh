#!/usr/bin/env bash
# Fase 2 del POC: deja HANA Express con el agente Backint de Google montado dentro del
# contenedor y ejecuta un respaldo real a Cloud Storage.
#
# Se corre como root en la VM, después de que el agente ya se instaló en el host con
# /usr/sap/HXE/SYS/global/hdb/opt/backint/backint-gcs.
set -uo pipefail
LOG=/var/log/pisa-backint.log
exec > >(tee -a "$LOG") 2>&1
echo "== inicio $(date -Is)"

SID=HXE
BUCKET=pisa-hana-backint-poc-backups
AGENT_SRC=/usr/sap/$SID/SYS/global/hdb/opt/backint/backint-gcs
AGENT_DST=/opt/bg/backint-gcs
HDB=/usr/sap/$SID/HDB90
PW="$(cat /root/hxe.pw)"

step() { echo "[$(date +%T)] $*"; }

# 1. Agente al host, listo para montarse
step "preparando $AGENT_DST"
mkdir -p /opt/bg
if [ ! -d "$AGENT_DST" ]; then cp -r "$AGENT_SRC" /opt/bg/; fi

# El archivo de configuración del agente 1.0.33 es parameters.json (no parameters.txt).
cat > "$AGENT_DST/parameters.json" <<JSON
{
  "bucket": "$BUCKET",
  "log_to_cloud": true
}
JSON
rm -f "$AGENT_DST/parameters.txt"

# El wrapper backint escribe java_std.log y java_err.log en el directorio actual, que
# dentro del contenedor no es escribible por hxeadm (uid 12000): moría antes de arrancar
# Java y HANA reportaba "No additional information was received". Los redirigimos al
# propio directorio del agente, usando la ruta que tiene DENTRO del contenedor.
AGENTE_EN_CONTENEDOR=/usr/sap/$SID/SYS/global/hdb/opt/backint/backint-gcs
sed -i "s#>java_std.log#>$AGENTE_EN_CONTENEDOR/java_std.log#;s#>java_err.log#>$AGENTE_EN_CONTENEDOR/java_err.log#" "$AGENT_DST/backint"

# HANA no ejecuta el backint del agente: ejecuta hdbbackint, que es una copia del wrapper.
cp "$AGENT_DST/backint" /opt/bg/hdbbackint
chmod +x "$AGENT_DST/backint" /opt/bg/hdbbackint
chmod -R 777 "$AGENT_DST"

# 2. Password para el arranque del contenedor
printf '{"master_password":"%s"}' "$PW" > /hana/data/hxe/password.json
chmod 644 /hana/data/hxe/password.json

# 3. Contenedor con el agente montado
step "recreando el contenedor con el agente montado"
docker rm -f hxe >/dev/null 2>&1
docker run -d --name hxe -h hxehost \
  -v /hana/data/hxe:/hana/mounts \
  -v "$AGENT_DST":/usr/sap/$SID/SYS/global/hdb/opt/backint/backint-gcs \
  -v /opt/bg/hdbbackint:/usr/sap/$SID/SYS/global/hdb/opt/hdbbackint \
  --ulimit nofile=1048576:1048576 --security-opt seccomp=unconfined \
  saplabs/hanaexpress:latest \
  --passwords-url file:///hana/mounts/password.json --agree-to-sap-license 2>&1 | tail -1

step "esperando HANA"
for i in $(seq 1 120); do
  docker logs hxe 2>&1 | grep -q "Startup finished" && break
  sleep 15
done
docker logs hxe 2>&1 | tail -3

HSQL="/usr/sap/$SID/HDB90/exe/hdbsql -i 90 -u SYSTEM -p $PW -x -a"
run_sql() { docker exec hxe bash -lc "$HSQL -d $1 \"$2\""; }

# 4. global.ini [backup] en el tenant
step "configurando global.ini"
P=$AGENT_DST/parameters.json
run_sql HXE "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','catalog_backup_parameter_file') = '$P' WITH RECONFIGURE"
run_sql HXE "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','catalog_backup_using_backint') = 'true' WITH RECONFIGURE"
run_sql HXE "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','data_backup_parameter_file') = '$P' WITH RECONFIGURE"
run_sql HXE "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_parameter_file') = '$P' WITH RECONFIGURE"
run_sql HXE "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_using_backint') = 'true' WITH RECONFIGURE"

# 5. Respaldo real
TS=$(date +%Y%m%d_%H%M%S)
step "respaldo PISA_$TS"
run_sql HXE "BACKUP DATA USING BACKINT ('PISA_$TS')"
run_sql HXE "SELECT BACKUP_ID, STATE_NAME FROM M_BACKUP_CATALOG ORDER BY SYS_START_TIME DESC LIMIT 3"

step "log del agente"
tail -n 15 "$AGENT_DST/java_std.log" 2>/dev/null
tail -n 15 "$AGENT_DST/java_err.log" 2>/dev/null

# 6. Objetos en el bucket
step "objetos en el bucket"
TOKEN=$(curl -s -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s -H "Authorization: Bearer $TOKEN" "https://storage.googleapis.com/storage/v1/b/$BUCKET/o?maxResults=50" | head -c 3000

step "listo $(date -Is)"
