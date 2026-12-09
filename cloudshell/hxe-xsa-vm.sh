#!/usr/bin/env bash
# SIN PROBAR. Prepara en Google Cloud (Free Trial) una VM para SAP HANA Express Server+Apps (XSA) y SHINE.
# Se ejecuta en Cloud Shell. Etapas: ./hxe-xsa-vm.sh crear | subir-paquete | instalar | apagar | encender | borrar
# Requisitos oficiales: HXE Server+Apps pide 24 GB de RAM mínimo (32 recomendados) y 120 GB de disco.
# Trial: máximo 8 núcleos simultáneos, sin Marketplace, sin GPU, sin aumento de cuota, sin Windows.
set -euo pipefail
P=${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project)}; Z=${ZONE:-us-central1-a}; VM=${VM:-hxe-xsa}
TYPE=${TYPE:-n2-highmem-4}   # 4 vCPU, 32 GB (aprox. 0.26 USD/h según tablas públicas; confirma en https://cloud.google.com/compute/vm-instance-pricing)
DISK=${DISK:-150}; BUCKET=${BUCKET:-${P}-hxe-paquetes}
case "${1:-}" in
crear)
  gcloud services enable compute.googleapis.com storage.googleapis.com
  gcloud storage buckets create "gs://$BUCKET" --location=us-central1 2>/dev/null || true
  # Imagen pública de Ubuntu 22.04 (no es Marketplace). SLES es la plataforma oficial de HXE; Ubuntu no está soportada formalmente por SAP.
  gcloud compute instances create "$VM" --zone="$Z" --machine-type="$TYPE" \
    --image-family=ubuntu-2204-lts --image-project=ubuntu-os-cloud \
    --boot-disk-size="${DISK}GB" --boot-disk-type=pd-balanced \
    --scopes=storage-rw --metadata=enable-oslogin=TRUE
  echo "VM creada. Siguiente: registra tu cuenta SAP, baja hxe.tgz y hxexsa.tgz con el Download Manager,"
  echo "y súbelos con: gcloud storage cp hxe.tgz hxexsa.tgz gs://$BUCKET/   (o usa 'subir-paquete')";;
subir-paquete)
  gcloud storage cp "${2:?ruta de hxe.tgz}" "${3:?ruta de hxexsa.tgz}" "gs://$BUCKET/";;
instalar)
  gcloud compute ssh "$VM" --zone="$Z" --command "set -e
    sudo apt-get update -y && sudo apt-get install -y libaio1 libnuma1 uuid-runtime libltdl7 libtool-bin unzip chrony openjdk-17-jre-headless
    sudo hostnamectl set-hostname hxehost
    gcloud storage cp gs://$BUCKET/hxe.tgz gs://$BUCKET/hxexsa.tgz /tmp/ && cd /tmp && tar xzf hxe.tgz && tar xzf hxexsa.tgz
    echo 'Siguiente paso manual: sudo /tmp/HANA_EXPRESS_20/setup_hxe.sh (elige Server + Apps). Pide una contraseña maestra que tú defines en la VM, no en chat.'";;
apagar)  gcloud compute instances stop "$VM" --zone="$Z";;       # apagada solo cobra disco (aprox. 0.10 USD/GB-mes)
encender) gcloud compute instances start "$VM" --zone="$Z";;
borrar)  gcloud compute instances delete "$VM" --zone="$Z" --quiet; gcloud storage rm -r "gs://$BUCKET" || true;;
*) sed -n 1,6p "$0";;
esac
