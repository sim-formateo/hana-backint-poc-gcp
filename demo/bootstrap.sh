#!/usr/bin/env bash
# Levanta el entorno real: HANA Express + destinos SFTP y S3 (RustFS (compatible S3) con Object Lock) + API + túnel.
# Se lanza solo al arrancar el Codespace (postStartCommand). No necesita GITHUB_TOKEN:
# si existe, publica el avance en la rama "codespace-log"; si no, el avance queda en /workspaces/.pisa/boot.log.
set -uo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD; W=/workspaces/.pisa; mkdir -p $W
LOG=$W/boot.log
# un solo bootstrap a la vez
exec 9>"$W/bootstrap.lock"
if ! flock -n 9; then echo "[$(date +%T)] ya hay un bootstrap corriendo; salgo"; exit 0; fi
exec > >(tee -a $LOG) 2>&1
REPO="${GITHUB_REPOSITORY:-sim-formateo/hana-backint-poc-gcp}"
TOKEN="${GITHUB_TOKEN:-}"
GIT="git -c user.name=pisa -c user.email=pisa@users.noreply.github.com"
publish() { # publish <archivo>... en la rama codespace-log (solo si hay token)
  [ -n "$TOKEN" ] || return 0
  local d=$W/pub; rm -rf $d
  git clone -q --depth 1 -b codespace-log "https://x-access-token:${TOKEN}@github.com/${REPO}.git" $d 2>/dev/null || { git init -q $d; git -C $d checkout -q -b codespace-log; }
  for f in "$@"; do cp "$f" $d/; done
  $GIT -C $d add -A
  $GIT -C $d commit -q -m "estado $(date -u +%FT%TZ)" 2>/dev/null
  git -C $d push -q -f "https://x-access-token:${TOKEN}@github.com/${REPO}.git" codespace-log 2>&1 | tail -1
  return 0
}
step() { echo "[$(date +%T)] $*"; cp $LOG $W/boot-log.txt; publish $W/boot-log.txt; }
step "inicio"
# El puerto 8080 vuelve a privado en cada reinicio del Codespace (politica de Codespaces).
# Se repone en publico aqui, al principio, para que el hub llegue en cuanto el API levante.
# El token llega como secreto de Codespaces: en el entorno del postStart no siempre esta,
# pero Codespaces lo deja escrito en /workspaces/.codespaces/shared/.env, asi que se lee de ahi.
ENVF=/workspaces/.codespaces/shared/.env
CS_NAME=$(grep -m1 '^CODESPACE_NAME=' $ENVF 2>/dev/null | cut -d= -f2)
TOK_PUERTO="${CODESPACES_PORTS_TOKEN:-}"
[ -n "$TOK_PUERTO" ] || TOK_PUERTO=$(grep -m1 '^CODESPACES_PORTS_TOKEN=' $ENVF 2>/dev/null | cut -d= -f2-)
[ -n "$TOK_PUERTO" ] || TOK_PUERTO="${GITHUB_TOKEN:-}"
# Se usa la API de tuneles que hay detras de "gh codespace ports visibility" (DELETE + PUT del
# puerto con acceso anonimo). Se hace con curl porque gh, dentro del contenedor, se queda colgado.
puerto_publico() {
  local j vals tid cl mt u
  j=$(curl -s -m 20 -H "Authorization: Bearer $TOK_PUERTO" -H 'Accept: application/vnd.github+json' \
        "https://api.github.com/user/codespaces/$CS_NAME?internal=true&refresh=true" 2>/dev/null)
  vals=$(printf '%s' "$j" | python3 -c 'import sys,json
t=json.load(sys.stdin)["connection"]["tunnelProperties"]
print(t["tunnelId"]); print(t["clusterId"]); print(t["managePortsAccessToken"])' 2>/dev/null)
  tid=$(printf '%s\n' "$vals" | sed -n 1p); cl=$(printf '%s\n' "$vals" | sed -n 2p); mt=$(printf '%s\n' "$vals" | sed -n 3p)
  [ -n "$tid" ] && [ -n "$cl" ] && [ -n "$mt" ] || { echo "sin-datos"; return 0; }
  u="https://$cl.rel.tunnels.api.visualstudio.com/tunnels/$tid/ports/8080?includePorts=true&api-version=2023-09-27-preview"
  curl -s -m 20 -o /dev/null -X DELETE -H "Authorization: Tunnel $mt" "$u" 2>/dev/null
  curl -s -m 20 -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Tunnel $mt" \
    -H 'Content-Type: application/json;charset=UTF-8' -H 'If-None-Match: *' \
    -d '{"portNumber":8080,"labels":["UserForwardedPort"],"protocol":"http","accessControl":{"entries":[{"type":"Anonymous","subjects":[],"scopes":["connect"]}]},"portForwardingUris":null,"inspectionUri":""}' "$u" 2>/dev/null
}
abrir_puerto() { # abre_puerto <etiqueta>: un intento y aviso honesto si no se puede
  local c=""
  if [ -z "$TOK_PUERTO" ] || [ -z "$CS_NAME" ]; then step "puerto 8080: sin token, se queda como este ($1)"; return 0; fi
  c=$(puerto_publico)
  if [ "$c" = "201" ]; then step "puerto 8080 en publico ($1)"; return 0; fi
  # Medido el 10 dic: desde dentro de la propia codespace, la API de GitHub no devuelve
  # connection.tunnelProperties (ni con internal=true&refresh=true), asi que no hay token de
  # tunel con el que reponer el puerto. Este intento solo sirve si algun dia lo devuelve.
  step "puerto 8080 en private: no se puede reponer desde dentro (respuesta ${c:-ninguna}). Se repone desde fuera con: gh codespace ports visibility 8080:public -c $CS_NAME"
}
abrir_puerto "inicio"
[ -f $W/hana.pw ] || python3 -c "import secrets,string;a=string.ascii_letters+string.digits;print('Aa1'+''.join(secrets.choice(a) for _ in range(16)))" > $W/hana.pw
HP=$(cat $W/hana.pw)
sudo mkdir -p /tmp/data/hxe/backup /tmp/data/dest/sftp /tmp/data/dest/s3 && sudo chmod -R 777 /tmp/data
echo "{\"master_password\":\"$HP\"}" > /tmp/data/hxe/password.json && chmod 644 /tmp/data/hxe/password.json
printf 'vm.max_map_count=2147483647\nfs.file-max=20000000\nfs.aio-max-nr=18446744073709551615\nvm.swappiness=10\n' | sudo tee /etc/sysctl.d/99-hana.conf >/dev/null; sudo sysctl --system >/dev/null 2>&1
if ! docker info 2>/dev/null | grep -q "/tmp/docker"; then
  sudo pkill dockerd; sleep 3; sudo mkdir -p /tmp/docker
  sudo nohup dockerd --data-root /tmp/docker > /tmp/dockerd.log 2>&1 &
  sleep 12
fi
step "descargando HANA Express (grande, 10-20 min)"
sudo docker pull saplabs/hanaexpress:latest 2>&1 | tail -2
sudo docker rm -f hxe >/dev/null 2>&1
sudo docker run -d --name hxe -h hxehost -v /tmp/data/hxe:/hana/mounts \
  --ulimit nofile=1048576:1048576 --security-opt seccomp=unconfined \
  saplabs/hanaexpress:latest --passwords-url file:///hana/mounts/password.json --agree-to-sap-license 2>&1 | tail -1
step "HANA arrancando"
for i in $(seq 1 120); do sudo docker logs hxe 2>&1 | grep -q "Startup finished" && break; sleep 15; done
rm -f /tmp/data/hxe/password.json; sudo docker logs hxe 2>&1 | tail -3 > $W/hxe-tail.txt; step "HANA: $(tail -1 $W/hxe-tail.txt)"
# destinos reales: SFTP y S3 (RustFS (compatible S3) con Object Lock)
sudo docker rm -f sftp minio s3 >/dev/null 2>&1
SP=$(python3 -c "import secrets;print(secrets.token_hex(8))"); echo $SP > $W/sftp.pw
sudo docker run -d --name sftp -p 2223:22 -v /tmp/data/dest/sftp:/home/respaldos/hana atmoz/sftp respaldos:$SP:1001 2>&1 | tail -1
MP=$(python3 -c "import secrets;print(secrets.token_hex(10))"); echo $MP > $W/minio.pw
sudo docker run -d --name s3 -p 9000:9000 -e RUSTFS_ACCESS_KEY=pisaadmin -e RUSTFS_SECRET_KEY=$MP -v /tmp/data/dest/s3:/data rustfs/rustfs:latest /data 2>&1 | tail -1
sleep 8
pip install -q boto3 >/dev/null 2>&1; pip install -q google-auth >/dev/null 2>&1; sleep 5
python3 - <<EOF
import boto3
s=boto3.client('s3',endpoint_url='http://localhost:9000',aws_access_key_id='pisaadmin',aws_secret_access_key='$MP',region_name='us-east-1')
s.create_bucket(Bucket='hana-archivo',ObjectLockEnabledForBucket=True)
s.put_object_lock_configuration(Bucket='hana-archivo',ObjectLockConfiguration={'ObjectLockEnabled':'Enabled','Rule':{'DefaultRetention':{'Mode':'COMPLIANCE','Days':1}}})
EOF
curl -s https://rclone.org/install.sh | sudo bash >/dev/null 2>&1; step "destinos listos; $(rclone version 2>/dev/null | head -1)"
# datos de ejemplo tipo S/4HANA
H="sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p $HP -x -a"
$H "CREATE SCHEMA SAPHANADB" 2>&1 | tail -1
# esquema completo de ejemplo (el que usa demo/app.py): se recrea desde demo/seed.sql
for t in ACDOCA MSEG VBAP; do $H "DROP TABLE SAPHANADB.$t" >/dev/null 2>&1; done
grep -v '^DROP TABLE' demo/seed.sql | sudo docker exec -i hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p "$HP" -x -a -C 2>&1 | tail -2
step "datos de ejemplo cargados"
# El esquema del port de SHINE vive dentro del contenedor de HANA, que se recrea en cada
# arranque: si falta, se vuelve a cargar desde demo/shine-port/shine_port.sql.gz (unos 90 s).
PSQL=$ROOT/demo/shine-port/shine_port.sql.gz
if [ -f "$PSQL" ]; then
  N=$($H 'SELECT COUNT(*) FROM "SAP_HANA_DEMO"."SO.Header"' 2>/dev/null | grep -oE '^[0-9]+' | head -1)
  if [ "${N:-0}" = "0" ]; then
    step "port de SHINE: el esquema no esta, cargando desde el paquete (unos 90 s)"
    $H 'CREATE SCHEMA "SAP_HANA_DEMO"' >/dev/null 2>&1
    gunzip -c "$PSQL" > /tmp/shine_port.sql
    sudo docker cp /tmp/shine_port.sql hxe:/tmp/shine_port.sql >/dev/null 2>&1
    sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p "$HP" -x -a -C -I /tmp/shine_port.sql > /tmp/shine_port.out 2>&1
    step "port de SHINE: $(grep -icE 'error|invalid' /tmp/shine_port.out) lineas de error; $(sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p "$HP" -x -a -C 'SELECT COUNT(*) FROM "SAP_HANA_DEMO"."SO.Header"' 2>&1 | tail -1) pedidos de venta"
  else
    step "port de SHINE: ya estaba cargado ($N pedidos de venta)"
  fi
fi
# API + UI
export PISA_HANA_PW=$HP PISA_MINIO_PW=$MP PISA_SFTP_PW=$SP PISA_ROOT=$ROOT PISA_W=$W
nohup sudo -E python3 $ROOT/api/server.py > $W/api.log 2>&1 &
sleep 2; curl -s localhost:8080/api/health | head -c 200
# aplicación de ejemplo (ERP) en el puerto 8081; la consola la sirve en /app/
sudo pkill -f "demo/app.py" >/dev/null 2>&1
nohup sudo -E python3 $ROOT/demo/app.py > $W/app.log 2>&1 &
for i in $(seq 1 15); do curl -s -o /dev/null localhost:8081/ && break; sleep 2; done
step "aplicación ERP en 8081: $(curl -s -o /dev/null -w '%{http_code}' localhost:8081/)"
# URL estable: el puerto 8080 del Codespace en publico (sin tuneles de terceros).
# El nombre del Codespace sale del archivo de entorno de Codespaces; si no esta, se usa el conocido.
CS_NAME=$(grep -m1 '^CODESPACE_NAME=' /workspaces/.codespaces/shared/.env 2>/dev/null | cut -d= -f2)
U="https://${CS_NAME:-pisa-hana-real-j47x6vv94rr2prg}-8080.app.github.dev"
echo "{\"api\":\"$U\",\"t\":\"$(date -u +%FT%TZ)\"}" > $W/endpoint.json
step "listo: $U"
# mantener vivo y re-publicar el estado
while true; do
  sleep 120
  cp $W/api.log $W/api-log.txt; publish $W/endpoint.json $W/api-log.txt $W/boot-log.txt
done
