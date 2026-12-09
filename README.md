# Versión REAL (Codespace, costo 0): qué es real y qué es simulado

**Real, probado el 9 dic 2026:** SAP HANA Express (tenant HXE) con datos de ejemplo (SAPHANADB.ACDOCA 3.0 M, MSEG 1.5 M, VBAP 0.8 M filas);
`BACKUP DATA USING FILE` real; copia a SFTP (contenedor atmoz/sftp, puerto 2223) y a S3 (RustFS con Object Lock COMPLIANCE 1 día, bucket hana-archivo);
verificación SHA-256, `rclone check` y `hdbbackupcheck`; API con login (scrypt) y roles Administrador/Operador/Auditor aplicados en el servidor; UI servida por la misma API.

**Simulado o no incluido:** Backint hacia Google Cloud Storage (requiere cuenta de facturación con tarjeta; el guion `poc.sh` y `TUTORIAL.md` lo documentan pero no se han corrido de punta a punta),
SSO real, S/4HANA instalado y VM con escritorio gráfico (los datos S/4HANA de la UI son de ejemplo), restauración a productivo (solo se registra una solicitud de aprobación),
y SFTP/S3 viven en el mismo Codespace (no son externos). La pantalla de demo en GitHub Pages es 100 % simulada.

## Ciclo de restauración y app de ejemplo
- `demo/seed.sql`: datos de ejemplo con columnas tipo ERP (ACDOCA 3.0 M, MSEG 1.5 M, VBAP 0.8 M).
- `demo/restore_cycle.sh <respaldo>`: baja el respaldo de S3, verifica SHA-256/rclone/hdbbackupcheck y lo restaura con RECOVER DATA en un tenant separado HXR; compara con el origen.
- `demo/app.py`: aplicación de ejemplo (no es S/4HANA) que lee origen (HXE) o restaurado (HXR). Puerto 8081.

## Reiniciar el entorno
1. En GitHub crea un Codespace de este repo (máquina de 4 núcleos, 16 GB; imagen universal definida en `.devcontainer`).
2. En su terminal: `GITHUB_TOKEN=<token> GITHUB_REPOSITORY=sim-formateo/hana-backint-poc-gcp bash demo/bootstrap.sh`. Tarda unos 10 minutos (HANA arranca en ~4).
3. El script crea HANA, los destinos, los datos, la API (puerto 8080) y un túnel gratuito de Cloudflare; la URL queda en `endpoint.json` de la rama `codespace-log` y en `/workspaces/.pisa/tunnel.log`.
4. Usuarios: `api/users.json` guarda solo hashes (ana.torres admin, luis.paredes operador, marta.ruiz auditor). Las contraseñas no están en el repo.
5. Si el Codespace se detiene, vuelve a ejecutar el paso 2. Hay que detener el Codespace al terminar para no gastar horas gratis.

Notas aprendidas: el disco raíz es pequeño (Docker usa /tmp); HANA Express necesita `seccomp=unconfined` y no admite los sysctl kernel.shm*; el puerto 2222 lo usa el SSH del Codespace.

---

# POC: Respaldos SAP HANA con Backint en Google Cloud (costo cero, escalable)

Demuestra de punta a punta: **SAP HANA → Backint → Google Cloud Storage (GCS)**, con seguridad por defecto,
y cómo crece de laboratorio a producción. Todo con servicios gratuitos o de prueba.

> Estado: guion de automatización + documentación. **Aún no se ha corrido de punta a punta**; haz un ensayo
> completo antes de la demo (ver "Limitaciones").

## Ejecutar todo en una VM de Google (gratis con el trial)
[![Abrir en Cloud Shell](https://gstatic.com/cloudssh/images/open-btn.svg)](https://shell.cloud.google.com/cloudshell/open?cloudshell_git_repo=https://github.com/sim-formateo/hana-backint-poc-gcp&cloudshell_tutorial=TUTORIAL.md)

Abre el repo en Google Cloud Shell y sigue `TUTORIAL.md`: ahí se ve y se ejecuta todo el proceso (infraestructura, HANA, Backint, respaldo, verificación, restauración y limpieza).

## Consola web (demo)
UI móvil con estado, avance, historial, política, destinos y restauración: https://sim-formateo.github.io/hana-backint-poc-gcp/ui/ (datos simulados; se conecta a la API real en la fase 1).

## Qué usa (todo gratis o de prueba)
| Pieza | Opción gratuita | Fuente |
|---|---|---|
| HANA de prueba | SAP HANA, express edition (gratis, hasta 32 GB de memoria) en Docker | https://hub.docker.com/r/saplabs/hanaexpress |
| Nube | Google Cloud Free Trial: 300 USD por 90 días, sin cobro automático | https://cloud.google.com/free |
| Almacén de respaldos | Cloud Storage (5 GB/mes gratis siempre + crédito del trial) | https://cloud.google.com/storage |
| Agente Backint | Google Cloud's Agent for SAP (open source) | https://github.com/GoogleCloudPlatform/sapagent |
| Guía oficial | Configurar Backint | https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/configure-backint-backup-recovery |

## Sobre "S3"
Google Cloud Storage es el equivalente de S3 en Google y es el destino nativo del agente Backint de Google.
Si el cliente exige S3 de AWS, el patrón es idéntico con el AWS Backint Agent; esta POC se queda en Google porque
el cliente ya está migrado a Google Cloud.

## Arquitectura
```
 HANA Express (Docker, VM sin IP pública)
   └─ hdbbackint ──> Google Cloud's Agent for SAP ──(HTTPS, cuenta de servicio, sin llaves)──> bucket GCS
                                                                  │ IAM mínimo, acceso uniforme,
 Acceso admin: Identity-Aware Proxy (sin puerto 22 abierto)       │ sin acceso público, ciclo de vida
```

## Pasos
```bash
git clone <tu-repo> && cd hana-backint-poc-gcp
cp config.env.example config.env     # edita PROJECT_ID y BUCKET
gcloud auth login && gcloud auth application-default login
./poc.sh up          # APIs, cuenta de servicio, bucket seguro, VM privada
./poc.sh hana        # instala Docker y arranca HANA Express (10-20 min)
./poc.sh backint     # instala/configura Backint contra el bucket
./poc.sh backup      # crea 5 millones de filas y hace BACKUP DATA USING BACKINT
./poc.sh verify      # evidencia: objetos en el bucket + catálogo de HANA
./poc.sh restore-test# guion de restauración y medición de RTO/RPO
./poc.sh down        # borra todo (costo cero al terminar)
```

## Seguridad (lo que se explica en la demo)
- **Sin llaves descargables**: la VM usa una cuenta de servicio adjunta; no hay JSON de credenciales.
- **Mínimo privilegio**: rol `storage.objectAdmin` solo sobre el bucket, no sobre el proyecto.
- **Bucket cerrado**: acceso uniforme + prevención de acceso público.
- **VM sin IP pública**; SSH por IAP; Shielded VM.
- **Cifrado**: en reposo con llave de Google por defecto; opcional llave propia (`kms_key`) o `encryption_key` en `parameters.json`; o cifrado de respaldo de HANA. Nota de Google: `parallel_streams` no se combina con `kms_key`/`encryption_key`.
- **Inmutabilidad opcional**: `object_retention_time` / `object_retention_mode` (protege contra ransomware).

## Escalar a producción
| Tema | Laboratorio | Producción |
|---|---|---|
| HANA | Express, 1 nodo | HANA certificada en Compute Engine, scale-up o scale-out (agente en cada nodo) |
| Bucket | `US` multi-región | Dual/multi-región; Google indica que las regionales son solo para pruebas |
| Rendimiento | 4 canales | `parallel_data_backup_backint_channels` y `parallel_streams` según disco y red |
| Costo | Lifecycle 30 d Nearline, 90 d borrar | Clases por retención (Nearline/Coldline/Archive), compresión |
| Operación | Manual | Terraform, Cloud Monitoring, prueba de restauración periódica |

## Guion de demo (10 min)
1. Arquitectura y seguridad (diagrama de arriba).
2. `./poc.sh verify`: muestra los objetos reales en el bucket.
3. Restauración y tiempo medido. Un respaldo que no se restaura no cuenta.
4. Tabla de escalamiento y costos. Preguntas del cliente: tamaño, retención, RPO/RTO, soporte escrito del proveedor.

## Limitaciones (decirlas de frente en la demo)
- SAP HANA Express es para desarrollo; **no está certificada ni soportada** para producción ni confirmé soporte oficial de Backint en ella. Es un banco de pruebas del mecanismo. Producción requiere HANA certificada en Google Cloud.
- El agente de Google está soportado en Compute Engine; fuera de ahí Google pide un caso con SAP (componente BC-OP-LNX-GOOGLE).
- Instalar el agente dentro del contenedor SUSE puede requerir seguir la guía oficial a mano.
- HANA Express necesita al menos 16 GB de RAM: cuesta del crédito del trial (revisa tarifa en la calculadora de precios antes de dejarla prendida). Apaga con `./poc.sh down`.
- La instancia es 90 y el SID HXE (valores por defecto de HANA Express).
