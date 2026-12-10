# Bitácora: respaldo de SAP HANA a Google Cloud Storage con Backint

Registro cronológico de lo que se hizo en Google Cloud para este POC, con la evidencia de cada paso.
Zona horaria: America/Mexico_City (CST, UTC-6).

Cuenta de Google usada: la que el usuario guardó en el vault como "Google Cloud (cuenta del trial)".
No se registran contraseñas, códigos ni claves en este documento.

---

## 1. Verificación de la cuenta y de la prueba gratuita

| Hora | Acción | Evidencia |
| --- | --- | --- |
| 20:14 | Se abre la consola de Google Cloud. La sesión abierta era de otra cuenta (`jose.paredes9502@alumnos.udg.mx`), sin prueba gratuita activa. | Captura `cloud-browser-20261210-021507.png`: la consola ofrece "Comienza tu prueba gratuita". |
| 20:16 | Inicio de sesión con la cuenta del trial mediante el selector de cuentas de Google. | Pantalla "Elige cómo quieres iniciar sesión". |
| 20:17 | Google pidió verificación en dos pasos. Se eligió código por SMS al teléfono del usuario. | Pantalla "Se acaba de enviar un mensaje de texto con un código de verificación de 6 dígitos". |
| 20:19 | Código aceptado. Se marcó "No volver a preguntar en este dispositivo" con autorización del usuario. | Redirección a la consola con la sesión iniciada. |
| 20:19 | Google ofreció establecer dirección de casa y foto de perfil: se omitieron las dos. | Botón "Saltar" en ambas pantallas. |
| 20:20 | Estado de la prueba gratuita. | "Estado de la prueba gratuita: quedan $5,895.19 de crédito y 90 días". En la cuenta de facturación el importe se muestra como **MXN 5,895** (son los USD 300 del programa, convertidos). |
| 20:20 | Cuenta de facturación | Nombre "Mi cuenta de facturación", tipo Directa, ID `016FDC-16AEE8-C16254`, estado Activo, gasto últimos 30 días $0. |
| 20:20 | Crédito | "Crédito de bienvenida", 100% restante, valor original y restante MXN 5,895.19, vigencia 9 dic 2026 a 10 mar 2027. |
| 20:21 | Forma de pago | Visa •••• 2699 como principal (la del trial). Los cargos se aplican primero contra el crédito. |

## 2. Proyecto y APIs

| Hora | Acción | Evidencia |
| --- | --- | --- |
| 20:21 | Se crea el proyecto dedicado `pisa-hana-backint-poc` (el proyecto que existía era `gen-lang-client-0267542222`, creado por la API de Gemini). | Consola: "Estás usando la prueba gratuita. 0 de $5,895 créditos usados". |
| 20:30 | Se habilita **Compute Engine API** en el proyecto. | La consola ya abre "Instancias de VM" sin pedir habilitar la API. |

## 3. Decisiones técnicas y por qué

1. **HANA Express desde Docker Hub.** La imagen `saplabs/hanaexpress` es pública; no requiere cuenta SAP ni registro. Es la misma imagen que ya se usó en el Codespace, así que el comportamiento es conocido. Para arrancarla, la imagen exige el flag `--agree-to-sap-license`, que acepta la licencia de desarrollador de SAP HANA Express; el usuario lo autorizó explícitamente el 9 de diciembre a las 20:36.
2. **Agente oficial de Google, no un script propio.** El respaldo usa el *Cloud Storage Backint agent for SAP HANA* de Google Cloud (instalador `https://storage.googleapis.com/cloudsapdeploy/backint-gcs/install.sh`). Es el agente soportado por Google para Backint y es lo que se documenta en `https://docs.cloud.google.com/sap/docs/sap-hana-backint-guide`.
3. **Bucket con retención.** El bucket de destino se crea con política de retención de 1 día y acceso uniforme a nivel de bucket: los objetos no se pueden borrar ni sobrescribir durante ese plazo, que es la protección contra ransomware que se quiere mostrar.
4. **Una sola VM, apagada al terminar.** El costo corre por hora; la VM se apaga en cuanto termina la demostración.

## 4. Infraestructura creada

| Hora | Recurso | Detalle |
| --- | --- | --- |
| 20:43 | Instancia `hana-poc` | Zona `us-central1-a`, tipo `n2-highmem-4` (4 vCPU, 32 GB de RAM), disco de arranque 150 GB `pd-balanced`, Ubuntu 22.04 LTS, alcance `cloud-platform`. |
| 20:43 | Script de arranque | `gcp/install-gce.sh` del repositorio, pasado como `startup-script-url`. |

Costo estimado de la VM: ~USD 0.26 por hora ≈ MXN 5.1 por hora. Con el crédito disponible alcanzarían más de 1,100 horas de VM encendida.

## 5. Qué hace el script de arranque (`gcp/install-gce.sh`)

1. Instala Docker y utilidades.
2. Aplica parámetros de kernel que HANA necesita (`vm.max_map_count`, `fs.file-max`, `fs.aio-max-nr`, `vm.swappiness`).
3. Genera la contraseña maestra de HANA en la propia VM (`/root/hxe.pw`, permisos 600) y no se registra en ningún lado.
4. Crea el bucket `gs://pisa-hana-backint-poc-backups` en `us-central1` con retención de 1 día si no existe.
5. Descarga y arranca HANA Express (tenant `HXE`, SYSTEM, puertos 39013 y 39041-39045).
6. Instala el agente Backint de Google dentro del contenedor, como `hxeadm`.
7. Escribe `parameters.txt` con el bucket y configura en `global.ini` las claves de respaldo por Backint (datos, logs y catálogo) y las rutas base de catálogo y logs.
8. Carga tablas de ejemplo tipo ERP (`SAPHANADB.ACDOCA`, `SAPHANADB.MSEG`).
9. Ejecuta `BACKUP DATA USING BACKINT` y lista los objetos del bucket.

El log completo queda en la VM en `/var/log/pisa-setup.log`.

## 6. Pendientes al cierre de esta sección

- Confirmar en el log que HANA arrancó y que el respaldo terminó.
- Verificar los objetos en el bucket y correr una restauración de prueba.
- Capturar la consola de Cloud Storage con los objetos del respaldo.
- Documentar el gasto real de la consola de facturación cuando se actualice.
- Registro en SAP y demo SHINE (después del respaldo real).

## 7. Incidente y corrección: permisos de /hana/mounts

| Hora | Qué pasó | Evidencia |
| --- | --- | --- |
| 20:45 | El contenedor de HANA arrancó pero se detuvo al comprobar el montaje. | `docker logs hxe`: `ERROR: Insufficient permissions on /hana/mounts. Required permissions: rwx` |
| 21:15 | Se corrigió el script: `chmod -R 777 /hana/data/hxe` antes de arrancar el contenedor, y además el script ahora aborta con mensaje claro si detecta ese error o si HANA no arranca en 30 minutos, en lugar de seguir como si nada. | Commit `61b2856` en el repositorio. |
| 21:16 | Se relanzó el script en la misma VM (la imagen ya estaba descargada, así que fue inmediato). | Log: `[03:16:59] arrancando HANA`, contenedor `6c8e79a7d32...` |

Lección para la documentación: el directorio que se monta dentro del contenedor de HANA Express debe ser escribible por el usuario `hxeadm` (UID 1001); con permisos de root solamente, HANA no arranca.

## 8. Diagnóstico: por qué el primer respaldo falló

El primer intento de `BACKUP DATA USING BACKINT` terminó con código 1 y el bucket quedó vacío. HANA reportó:

```
447: backup could not be completed: [110507] Backint exited with exit code 1 instead of 0.
console output: No additional information was received,
[110203] Not all data could be written to /usr/sap/HXE/SYS/global/hdb/backint/DB_HXE/PISA_..._databackup_0_1.
Expected to write 4096, but wrote 0 bytes
```

El mensaje "No additional information was received" significa que el programa de Backint murió sin imprimir nada. Al revisar el agente aparecieron dos causas independientes:

### 8.1 El agente no lee `parameters.txt`, lee `parameters.json`

La versión 1.0.33 del agente de Google espera un archivo JSON:

```json
{
  "bucket": "pisa-hana-backint-poc-backups",
  "log_to_cloud": true
}
```

Lo que había escrito antes (`#BUCKET ...` en `parameters.txt`) no lo lee nadie: el agente arrancaba sin bucket de destino. Confirmado con la documentación oficial de configuración del agente.

### 8.2 HANA no ejecuta el `backint` del agente, ejecuta `hdbbackint`

HANA llama a `/usr/sap/HXE/SYS/global/hdb/opt/hdbbackint`, que es una copia del mismo wrapper. Ese wrapper redirige la salida de Java a archivos relativos:

```
-jar .../sap-backint-gcs-1.0.33.jar $ARGUMENTS >java_std.log 2>java_err.log
```

Dentro del contenedor el directorio de trabajo no es escribible por `hxeadm` (UID 12000), así que el shell moría en esa redirección, antes de arrancar la máquina virtual de Java. De ahí el silencio total y el código 1.

Evidencia: ejecutando el agente a mano con un directorio de trabajo escribible, Java arranca y responde con su ayuda y su lista de parámetros; con el directorio de trabajo original, falla en la línea 31 del wrapper.

### 8.3 Corrección aplicada

En `gcp/f.sh`:

1. Se escribe `parameters.json` con el bucket y `log_to_cloud`.
2. Se parchean **los dos** wrappers (`backint` y `hdbbackint`) para que escriban `java_std.log` y `java_err.log` dentro del directorio del agente, con la ruta que ese directorio tiene **dentro del contenedor** (`/usr/sap/HXE/SYS/global/hdb/opt/backint/backint-gcs/`), que es la única que existe desde dentro.
3. Se deja el directorio del agente con permisos de escritura para todos (`chmod -R 777`).
4. La consulta de verificación usa `SELECT BACKUP_ID, STATE_NAME FROM M_BACKUP_CATALOG` (la vista no tiene columna `SIZE`).

Commit `c14e61e` del repositorio.

### 8.4 Estado

Al cierre de esta sección el respaldo con las correcciones está en ejecución; el resultado y la verificación de objetos en el bucket se documentan en la siguiente sección en cuanto terminen.
