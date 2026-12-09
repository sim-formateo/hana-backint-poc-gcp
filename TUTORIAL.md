# Tutorial POC: respaldos SAP HANA con Backint en Google Cloud

Este tutorial corre en Google Cloud Shell (gratis, ya trae gcloud y git). Todo el proceso es visible y ejecutable.

## 1. Proyecto y configuración
Usa un proyecto con el Free Trial de Google Cloud (300 USD, 90 días).

```bash
cp config.env.example config.env
nano config.env      # cambia PROJECT_ID y BUCKET
gcloud config set project <TU_PROYECTO>
```

## 2. Infraestructura segura
```bash
./poc.sh up
```
Crea: bucket cerrado, cuenta de servicio con permiso solo en ese bucket, VM sin IP pública.

## 3. HANA Express de prueba
```bash
./poc.sh hana
```
Pide una contraseña maestra. Tarda 10 a 20 minutos. Revisa la VM con
`gcloud compute ssh hxe-poc --tunnel-through-iap -- sudo docker logs -f hxe` hasta ver "Startup finished!".

## 4. Backint hacia Cloud Storage
```bash
./poc.sh backint
```

## 5. Respaldo real y evidencia
```bash
./poc.sh backup
./poc.sh verify
```
`verify` lista los objetos en el bucket y el catálogo de respaldos de HANA.

## 6. Restauración
```bash
./poc.sh restore-test
```

## 7. Limpieza (deja el costo en cero)
```bash
./poc.sh down
```
