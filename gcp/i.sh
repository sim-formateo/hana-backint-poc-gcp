#!/usr/bin/env bash
# POC: respaldo real de SAP HANA (HANA Express en Docker) hacia Google Cloud Storage
# usando el agente oficial de Google Cloud: Cloud Storage Backint agent for SAP HANA.
#
# Se ejecuta como root en la VM de Compute Engine (n2-highmem-4, Ubuntu 22.04).
# Todo queda en /var/log/pisa-setup.log
#
# Estado que deja al terminar:
#   - contenedor hxe con HANA Express (tenant HXE, SYSTEM, puerto 39013/39041-45)
#   - agente Backint instalado en /usr/sap/HXE/SYS/global/hdb/opt/backint/backint-gcs
#   - global.ini [backup] apuntando a Backint y al bucket de GCS
#   - un respaldo completo de prueba y la lista de objetos en el bucket
set -uo pipefail

LOG=/var/log/pisa-setup.log
exec > >(tee -a "$LOG") 2>&1
echo "== inicio $(date -Is)"

META="http://metadata.google.internal/computeMetadata/v1"
PROJECT="${PROJECT:-$(curl -s -H 'Metadata-Flavor: Google' $META/project/project-id)}"
BUCKET="${BUCKET:-pisa-hana-backint-poc-backups}"
SID=HXE
INST=/usr/sap/$SID/SYS/global/hdb/opt/backint/backint-gcs
PW_FILE=/root/hxe.pw
STATE=/root/pisa-state

mkdir -p $STATE

step() { echo "[$(date +%T)] $*"; }

# ---------------------------------------------------------------- 1. Docker
if ! command -v docker >/dev/null; then
  step "instalando docker"
  apt-get update -y
  DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io curl jq python3 ca-certificates
  systemctl enable --now docker
fi

# ------------------------------------------------------- 2. kernel para HANA
printf 'vm.max_map_count=2147483647\nfs.file-max=20000000\nfs.aio-max-nr=18446744073709551615\nvm.swappiness=10\n' \
  > /etc/sysctl.d/99-hana.conf
sysctl --system >/dev/null 2>&1

# --------------------------------------------------------- 3. password HANA
if [ ! -s "$PW_FILE" ]; then
  python3 - > "$PW_FILE" <<'PY'
import secrets, string
a = string.ascii_letters + string.digits
print('Aa1#' + ''.join(secrets.choice(a) for _ in range(16)), end='')
PY
  chmod 600 "$PW_FILE"
fi
HP="$(cat $PW_FILE)"

# --------------------------------------------------------- 4. HANA Express
mkdir -p /hana/data/hxe
chmod -R 777 /hana/data/hxe
echo "{\"master_password\":\"$HP\"}" > /hana/data/hxe/password.json
chmod 644 /hana/data/hxe/password.json

step "docker pull saplabs/hanaexpress (10-20 min)"
docker pull saplabs/hanaexpress:latest 2>&1 | tail -2

docker rm -f hxe >/dev/null 2>&1
step "arrancando HANA"
docker run -d --name hxe -h hxehost -v /hana/data/hxe:/hana/mounts \
  --ulimit nofile=1048576:1048576 --security-opt seccomp=unconfined \
  saplabs/hanaexpress:latest \
  --passwords-url file:///hana/mounts/password.json --agree-to-sap-license 2>&1 | tail -1

STARTED=0
for i in $(seq 1 120); do
  if docker logs hxe 2>&1 | grep -q "Startup finished"; then STARTED=1; break; fi
  if docker logs hxe 2>&1 | grep -q "Insufficient permissions"; then
    echo "ERROR: el contenedor no puede escribir en /hana/mounts"; docker logs hxe 2>&1 | tail -5; exit 1
  fi
  sleep 15
done
if [ "$STARTED" != 1 ]; then echo "ERROR: HANA no arranco en 30 min"; docker logs hxe 2>&1 | tail -10; exit 1; fi
rm -f /hana/data/hxe/password.json
docker logs hxe 2>&1 | tail -3
docker exec hxe bash -lc "/usr/sap/$SID/HDB90/exe/hdbsql -i 90 -d $SID -u SYSTEM -p '$HP' -x -a 'select version from dummy'" \
  > $STATE/hana-version.txt 2>&1
step "HANA: $(tail -1 $STATE/hana-version.txt)"

# --------------------------------------------------------- 4b. bucket GCS
TOKEN=$(curl -s -H 'Metadata-Flavor: Google' $META/instance/service-accounts/default/token | jq -r .access_token)
if ! curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" \
      "https://storage.googleapis.com/storage/v1/b/$BUCKET" | grep -q 200; then
  step "creando bucket gs://$BUCKET con retencion de 1 dia"
  curl -s -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    "https://storage.googleapis.com/storage/v1/b?project=$PROJECT" \
    -d "{\"name\":\"$BUCKET\",\"location\":\"us-central1\",\"storageClass\":\"STANDARD\",\"iamConfiguration\":{\"uniformBucketLevelAccess\":{\"enabled\":true}},\"retentionPolicy\":{\"retentionPeriod\":\"86400\"}}" \
    | tee $STATE/bucket-create.json
fi

# ------------------------------------------------------ 5. agente Backint
step "instalando agente Backint de Google Cloud"
docker exec -u hxeadm hxe bash -lc '
  set -e
  cd /usr/sap/HXE/home
  curl -sO https://storage.googleapis.com/cloudsapdeploy/backint-gcs/install.sh
  chmod +x install.sh
  ./install.sh
' 2>&1 | tail -20

docker exec -u hxeadm hxe bash -lc "test -x $INST/backint && cat $INST/VERSION.txt" > $STATE/backint-version.txt 2>&1
step "backint: $(cat $STATE/backint-version.txt 2>/dev/null | head -1)"

# --------------------------------------------------------- 6. parameters.txt
docker exec -u hxeadm hxe bash -lc "cat > $INST/parameters.txt <<EOF
#BUCKET $BUCKET
#RETRIES 3
EOF
cat $INST/parameters.txt"

# ------------------------------------------------------- 7. global.ini HANA
HSQL="docker exec hxe bash -lc"
run_sql() {
  docker exec hxe bash -lc "/usr/sap/$SID/HDB90/exe/hdbsql -i 90 -d $SID -u SYSTEM -p '$HP' -x -a \"$1\""
}
step "configurando global.ini [backup]"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','catalog_backup_parameter_file') = '$INST/parameters.txt' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','catalog_backup_using_backint') = 'true' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','data_backup_parameter_file') = '$INST/parameters.txt' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_parameter_file') = '$INST/parameters.txt' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_using_backint') = 'true' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('persistence','basepath_catalogbackup') = '/usr/sap/$SID/HDB90/backup' WITH RECONFIGURE"
run_sql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('persistence','basepath_logbackup') = '/usr/sap/$SID/HDB90/backup' WITH RECONFIGURE"

# --------------------------------------------------------- 8. datos de prueba
step "cargando datos de prueba"
run_sql "CREATE SCHEMA SAPHANADB"
run_sql "CREATE COLUMN TABLE SAPHANADB.ACDOCA AS (SELECT GENERATED_PERIOD_START AS BELNR, RAND() AS HSL, 'MXN' AS RHCUR FROM SERIES_GENERATE_INTEGER(1,1,1000001))"
run_sql "CREATE COLUMN TABLE SAPHANADB.MSEG AS (SELECT GENERATED_PERIOD_START AS MBLNR, RAND() AS MENGE FROM SERIES_GENERATE_INTEGER(1,1,500001))"

# ------------------------------------------------------------ 9. respaldo
step "respaldo completo con Backint a gs://$BUCKET"
TS=$(date +%Y%m%d_%H%M%S)
run_sql "BACKUP DATA USING BACKINT ('PISA_$TS')" | tee $STATE/backup-$TS.txt
run_sql "SELECT BACKUP_ID, ENTRY_TYPE_NAME, STATE_NAME, SIZE FROM M_BACKUP_CATALOG ORDER BY SYS_START_TIME DESC LIMIT 5" | tee $STATE/backup-catalog.txt

step "objetos en el bucket"
TOKEN=$(curl -s -H 'Metadata-Flavor: Google' $META/instance/service-accounts/default/token | jq -r .access_token)
curl -s -H "Authorization: Bearer $TOKEN" "https://storage.googleapis.com/storage/v1/b/$BUCKET/o?maxResults=50" \
  | jq -r '.items[]? | "\(.name)  \(.size) bytes"' | tee $STATE/bucket-objects.txt
rm -f $STATE/token

step "listo $(date -Is)"
