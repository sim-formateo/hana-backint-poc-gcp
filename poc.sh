#!/usr/bin/env bash
# POC: respaldos SAP HANA (Backint) -> Google Cloud Storage
# Uso: ./poc.sh {up|hana|backint|backup|verify|restore-test|down|all}
set -euo pipefail
cd "$(dirname "$0")"
[ -f config.env ] || { echo "Falta config.env (copia config.env.example)"; exit 1; }
source config.env
SID_LC="$(echo "$HANA_SID" | tr 'A-Z' 'a-z')"
SSH="gcloud compute ssh $VM_NAME --zone $ZONE --project $PROJECT_ID --tunnel-through-iap --"
g() { gcloud --project "$PROJECT_ID" "$@"; }

up() {   # 1) Infra segura: APIs, SA mínima, bucket, VM sin IP pública
  g services enable compute.googleapis.com storage.googleapis.com iap.googleapis.com
  g iam service-accounts describe "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com" >/dev/null 2>&1 || \
    g iam service-accounts create "$SA_NAME" --display-name "HANA Backint POC"
  g storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
    g storage buckets create "gs://$BUCKET" --location "$BUCKET_LOCATION" \
      --uniform-bucket-level-access --public-access-prevention --default-storage-class STANDARD
  # permiso solo sobre ESTE bucket (no sobre el proyecto)
  g storage buckets add-iam-policy-binding "gs://$BUCKET" \
    --member "serviceAccount:$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com" --role roles/storage.objectAdmin
  # ciclo de vida: pasa a Nearline a los 30 d y borra a los 90 d (ajusta a tu retención)
  cat > /tmp/lifecycle.json <<LC
{"rule":[{"action":{"type":"SetStorageClass","storageClass":"NEARLINE"},"condition":{"age":30}},
         {"action":{"type":"Delete"},"condition":{"age":90}}]}
LC
  g storage buckets update "gs://$BUCKET" --lifecycle-file=/tmp/lifecycle.json
  g compute firewall-rules describe allow-iap-ssh >/dev/null 2>&1 || \
    g compute firewall-rules create allow-iap-ssh --network default --allow tcp:22 --source-ranges 35.235.240.0/20
  g compute instances describe "$VM_NAME" --zone "$ZONE" >/dev/null 2>&1 || \
    g compute instances create "$VM_NAME" --zone "$ZONE" --machine-type "$MACHINE_TYPE" \
      --image-family ubuntu-2204-lts --image-project ubuntu-os-cloud \
      --boot-disk-size 50GB --create-disk "name=$VM_NAME-data,size=${DATA_DISK_GB}GB,type=pd-balanced,auto-delete=yes" \
      --no-address --service-account "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com" \
      --scopes cloud-platform --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring
  echo "OK infra. Siguiente: ./poc.sh hana"
}

hana() { # 2) HANA Express en Docker
  read -r -s -p "Contraseña maestra HANA (min 8, mayús/minús/número): " HP; echo
  $SSH "bash -s" <<REMOTE
set -e
sudo mkfs.ext4 -q -F /dev/disk/by-id/google-$VM_NAME-data 2>/dev/null || true
sudo mkdir -p /data/hxe && sudo mount /dev/disk/by-id/google-$VM_NAME-data /data/hxe || true
sudo apt-get update -qq && sudo apt-get install -y -qq docker.io
printf 'vm.max_map_count=2147483647\nfs.file-max=20000000\nfs.aio-max-nr=18446744073709551615\nvm.memory_overcommit=0\nvm.swappiness=10\nkernel.shmmni=32768\n' | sudo tee /etc/sysctl.d/99-hana.conf >/dev/null
sudo sysctl --system >/dev/null
sudo chmod 777 /data/hxe
echo '{"master_password":"$HP"}' | sudo tee /data/hxe/password.json >/dev/null
sudo chmod 600 /data/hxe/password.json
sudo docker rm -f hxe 2>/dev/null || true
sudo docker run -d --name hxe -h hxehost \
  -p 39013:39013 -p 39017:39017 -p 39041-39045:39041-39045 -p 1128-1129:1128-1129 -p 59013-59014:59013-59014 \
  -v /data/hxe:/hana/mounts \
  --ulimit nofile=1048576:1048576 --sysctl kernel.shmmax=1073741824 \
  --sysctl net.ipv4.ip_local_port_range='40000 60999' --sysctl kernel.shmmni=524288 --sysctl kernel.shmall=8388608 \
  $HXE_IMAGE --passwords-url file:///hana/mounts/password.json --agree-to-sap-license
sudo shred -u /data/hxe/password.json 2>/dev/null || true
echo "Arrancando HANA (10-20 min). Revisa: sudo docker logs -f hxe  (espera 'Startup finished!')"
REMOTE
}

backint() { # 3) Google Cloud Agent for SAP + Backint dentro del contenedor
  $SSH "bash -s" <<REMOTE
set -e
# El agente es de Google: https://github.com/GoogleCloudPlatform/sapagent
# Guía oficial de instalación (elige tu SO): https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/install-config
# El contenedor HXE es SUSE; si zypper no encuentra el paquete, instala el rpm del repo oficial de Google
# siguiendo la guía y vuelve a correr este paso.
sudo docker exec -u 0 hxe bash -c 'command -v google_cloud_sap_agent >/dev/null || zypper --non-interactive install google-cloud-sap-agent' || \
  { echo "AVISO: instala el agente manualmente en el contenedor (ver guía) y repite"; exit 2; }
sudo docker exec -u ${SID_LC}adm hxe /usr/bin/google_cloud_sap_agent installbackint
sudo docker exec -u ${SID_LC}adm hxe /usr/bin/google_cloud_sap_agent configurebackint \
  -f=/usr/sap/$HANA_SID/SYS/global/hdb/opt/backint/backint-gcs/parameters.json -bucket=$BUCKET
sudo docker exec -u ${SID_LC}adm hxe /usr/bin/google_cloud_sap_agent status \
  -b=/usr/sap/$HANA_SID/SYS/global/hdb/opt/backint/backint-gcs/parameters.json -f=backint
REMOTE
  echo "Ahora apunta HANA a Backint (global.ini). Ver docs/ARQUITECTURA.md sección 'global.ini' o ejecuta ./poc.sh backup (lo aplica)."
}

hsql() { # ejecuta SQL en SYSTEMDB (instancia 90 = HANA Express)
  [ -n "${SP:-}" ] || { read -r -s -p "Contraseña SYSTEM: " SP; echo; }
  $SSH "sudo docker exec -u ${SID_LC}adm hxe bash -lc \"hdbsql -i 90 -d SYSTEMDB -u SYSTEM -p '$SP' \\\"$1\\\"\""
}

backup() { # 4) datos de prueba + backup real a GCS
  P="/usr/sap/$HANA_SID/SYS/global/hdb/opt/backint/backint-gcs/parameters.json"
  hsql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','data_backup_parameter_file')='$P' WITH RECONFIGURE"
  hsql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_parameter_file')='$P' WITH RECONFIGURE"
  hsql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','log_backup_using_backint')='true' WITH RECONFIGURE"
  hsql "ALTER SYSTEM ALTER CONFIGURATION ('global.ini','SYSTEM') SET ('backup','parallel_data_backup_backint_channels')='4' WITH RECONFIGURE"
  hsql "CREATE SCHEMA POC"
  hsql "CREATE COLUMN TABLE POC.VENTAS AS (SELECT GENERATED_PERIOD_START AS ID, RAND() AS MONTO FROM SERIES_GENERATE_INTEGER(1,1,5000001))"
  hsql "BACKUP DATA USING BACKINT ('poc_full_$(date +%Y%m%d_%H%M)')"
  echo "Backup lanzado. Verifica con: ./poc.sh verify"
}

verify() { # 5) evidencia: objetos en el bucket + catálogo HANA
  echo "== Objetos en gs://$BUCKET =="
  g storage ls -l -r "gs://$BUCKET/**" | tail -20
  hsql "SELECT TOP 5 ENTRY_TYPE_NAME, STATE_NAME, SYS_START_TIME, BACKUP_ID FROM SYS.M_BACKUP_CATALOG ORDER BY SYS_START_TIME DESC"
}

restore_test() { # 6) la prueba que importa: restaurar. Usa una VM/instancia HANA aparte (ver docs)
  cat <<'TXT'
Restauración (sobre una instancia HANA de PRUEBA, nunca producción):
  1. Detén el tenant/sistema.
  2. En HANA Studio/Cockpit o con SQL: RECOVER DATA USING BACKINT ('poc_full_...') CLEAR LOG
  3. Valida: SELECT COUNT(*) FROM POC.VENTAS;   -- debe dar 5000000
Documenta el tiempo (RTO) y el punto (RPO). Eso es lo que Pisa pidió demostrar.
TXT
}

down() { # 7) limpieza total: no cobra nada
  g compute instances delete "$VM_NAME" --zone "$ZONE" --quiet || true
  g storage rm -r "gs://$BUCKET" || true
  g iam service-accounts delete "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com" --quiet || true
  echo "Limpio. (Para borrar todo: gcloud projects delete $PROJECT_ID)"
}

case "${1:-}" in
  up) up;; hana) hana;; backint) backint;; backup) backup;; verify) verify;;
  restore-test) restore_test;; down) down;;
  all) up; hana; echo "Espera a 'Startup finished!' y luego: ./poc.sh backint && ./poc.sh backup && ./poc.sh verify";;
  *) sed -n '2,3p' "$0"; exit 1;;
esac
