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
# API + UI
export PISA_HANA_PW=$HP PISA_MINIO_PW=$MP PISA_SFTP_PW=$SP PISA_ROOT=$ROOT PISA_W=$W
nohup sudo -E python3 $ROOT/api/server.py > $W/api.log 2>&1 &
sleep 2; curl -s localhost:8080/api/health | head -c 200
# aplicación de ejemplo (ERP) en el puerto 8081; la consola la sirve en /app/
sudo pkill -f "demo/app.py" >/dev/null 2>&1
nohup sudo -E python3 $ROOT/demo/app.py > $W/app.log 2>&1 &
for i in $(seq 1 15); do curl -s -o /dev/null localhost:8081/ && break; sleep 2; done
step "aplicación ERP en 8081: $(curl -s -o /dev/null -w '%{http_code}' localhost:8081/)"
# túnel gratis (sin cuenta)
curl -sL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o $W/cloudflared && chmod +x $W/cloudflared
nohup $W/cloudflared tunnel --url http://localhost:8080 --no-autoupdate > $W/tunnel.log 2>&1 &
for i in $(seq 1 20); do U=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' $W/tunnel.log | head -1); [ -n "$U" ] && break; sleep 2; done
# Cloudflare limita los tuneles rapidos (429): si no hay URL, se usa localhost.run sin cuenta
if [ -z "$U" ]; then
  step "cloudflared sin URL ($(grep -oE 'failed with status [0-9]+' $W/tunnel.log | head -1)); probando localhost.run"
  nohup ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R 80:localhost:8080 nokey@localhost.run > $W/lhr.log 2>&1 &
  for i in $(seq 1 20); do U=$(grep -oE 'https://[a-z0-9]+\.app\.lhr\.life' $W/lhr.log | head -1); [ -n "$U" ] && break; sleep 2; done
fi
echo "{\"api\":\"$U\",\"t\":\"$(date -u +%FT%TZ)\"}" > $W/endpoint.json
step "listo: $U"
# mantener vivo y re-publicar el estado; si el tunel quedo vacio, reintentar
while true; do
  sleep 120
  if ! grep -q '"api":"http' $W/endpoint.json; then
    nohup ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R 80:localhost:8080 nokey@localhost.run > $W/lhr.log 2>&1 &
    sleep 20
    U=$(grep -oE 'https://[a-z0-9]+\.app\.lhr\.life' $W/lhr.log | head -1)
    if [ -n "$U" ]; then echo "{\"api\":\"$U\",\"t\":\"$(date -u +%FT%TZ)\"}" > $W/endpoint.json; step "tunel alterno: $U"; fi
  fi
  cp $W/api.log $W/api-log.txt; publish $W/endpoint.json $W/api-log.txt $W/boot-log.txt
done
