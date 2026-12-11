# Bitácora: respaldo de SAP HANA a Google Cloud Storage con Backint

Registro cronológico de lo que se hizo en Google Cloud para este POC, con la evidencia de cada paso.
Zona horaria: America/Mexico_City (CST, UTC-6).

No se publican datos de cuentas, facturación ni credenciales.

## 1. Verificación de la prueba gratuita (9 de diciembre)

Se verificó en Google Cloud que el proyecto de la prueba tenía crédito promocional vigente. No se cambió la forma de pago ni se contrató un plan de pago.

## 2. Proyecto y APIs

| Hora | Acción | Evidencia |
| --- | --- | --- |
| 20:21 | Se crea el proyecto dedicado `pisa-hana-backint-poc`. | Consola: "Estás usando la prueba gratuita. sin consumo registrado". |
| 20:30 | Se habilita **Compute Engine API** en el proyecto. | La consola ya abre "Instancias de VM" sin pedir habilitar la API. |

## 3. Decisiones técnicas y por qué

1. **HANA Express desde Docker Hub.** La imagen `saplabs/hanaexpress` es pública; no requiere cuenta SAP ni registro. Es la misma imagen que ya se usó en el Codespace, así que el comportamiento es conocido. Para arrancarla, la imagen exige el flag `--agree-to-sap-license`, que acepta la licencia de desarrollador de SAP HANA Express; el usuario lo autorizó explícitamente el 9 de diciembre a las 20:36.
2. **Agente oficial de Google, no un script propio.** El respaldo usa el *Cloud Storage Backint agent for SAP HANA* de Google Cloud (instalador `https://storage.googleapis.com/cloudsapdeploy/backint-gcs/install.sh`). Es la implementación anterior de Google. El camino actual es [Google Cloud Agent for SAP](https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/configure-backint-backup-recovery); el agente anterior se documenta en `https://docs.cloud.google.com/sap/docs/sap-hana-backint-guide`.
3. **Bucket con retención.** El bucket de destino se crea con política de retención de 1 día y acceso uniforme a nivel de bucket: los objetos no se pueden borrar ni sobrescribir durante ese plazo, que es la protección contra ransomware que se quiere mostrar.
4. **Una sola VM, apagada al terminar.** El costo corre por hora; la VM se apaga en cuanto termina la demostración.

## 4. Infraestructura creada

| Hora | Recurso | Detalle |
| --- | --- | --- |
| 20:43 | Instancia `hana-poc` | Zona `us-central1-a`, tipo `n2-highmem-4` (4 vCPU, 32 GB de RAM), disco de arranque 150 GB `pd-balanced`, Ubuntu 22.04 LTS, alcance `cloud-platform`. |
| 20:43 | Script de arranque | `gcp/install-gce.sh` del repositorio, pasado como `startup-script-url`. |

El cómputo encendido y el almacenamiento consumen crédito. Consultar el costo actual en Google Cloud antes de replicar.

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

El `777` fue un parche de diagnóstico, no una configuración recomendada. Verificar el UID/GID de la imagen (en la instancia probada fue 12000:79) y limitar la escritura a esa identidad.

## 8. Diagnóstico: por qué el primer respaldo falló

El primer intento de `BACKUP DATA USING BACKINT` terminó con código 1 y el bucket quedó vacío. HANA reportó:

```
447: backup could not be completed: [110507] Backint exited with exit code 1 instead of 0.
console output: No additional information was received,
[110203] Not all data could be written to /usr/sap/HXE/SYS/global/hdb/backint/DB_HXE/PISA_..._databackup_0_1.
Expected to write 4096, but wrote 0 bytes
```

HANA ejecuta `hdbbackint`. El contenedor inicial no tenía montados el programa ni los directorios del agente. Se usó una copia al contenedor solo para diagnóstico y se sustituyó por montajes persistentes: `opt/backint`, `opt/hdbbackint` y `backint`, bajo `/usr/sap/HXE/SYS/global/hdb`. Se conservó el volumen de datos. La VM volvió a ejecutar HANA y `SELECT 1 FROM DUMMY` respondió.

El wrapper seguía usando la ruta antigua `/opt/bg/backint-gcs`. Se corrigió el archivo del host a la ruta del montaje. Los errores `[2000002]` y `Permission denied` del archivo de argumentos cedieron al dar propiedad a `12000:79` en las rutas Backint y permiso de escritura a usuario/grupo, sin `777` en esas rutas. La salida del JAR está en `java_std.log` y `java_err.log`.

## 9. Estado verificado (10 de diciembre, 10:46 CST)

| Estado | Evidencia |
| --- | --- |
| Configurado | HANA invoca el wrapper y pasa el archivo de parámetros. El wrapper ejecuta el JAR **legacy 1.0.33**, no la implementación actual. |
| Alcanzable desde la VM | El listado autenticado de Cloud Storage devolvió HTTP 200 desde el host. La prueba dentro de Docker no alcanzó el servidor de metadatos. |
| Respaldo | No hay objeto de respaldo HANA verificado ni tamaño que reportar. Los archivos de evidencia, si los hay en el bucket, no son respaldos. |
| Descarga y restauración | No validadas. |
| SHINE | No se ha comprobado la importación de la unidad de entrega ni su ejecución. Una carga de tablas por CSV no equivale a instalar SHINE. |

El JAR legacy acepta su `parameters.txt` con prefijo literal `#BUCKET`; el JSON corresponde al agente moderno. El diagnóstico con el archivo de texto avanzó a autenticación, pero el acceso al servidor de metadatos falló dentro de Docker, por nombre y por IP. El host fija `net.ipv4.ip_forward=0` como control de red de GCE. No se modificó ese control ni se generó una llave para evitarlo.

Fuentes: [formato del agente legacy](https://docs.cloud.google.com/sap/docs/sap-hana-backint-guide) y [configuración del agente actual](https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/configure-backint-backup-recovery).

## 10. Cierre de publicación (10 de diciembre)

El repositorio y su sitio de demostración siguen públicos. La documentación vigente solo incluye datos técnicos del POC. Antes de publicar bitácoras, capturas o salidas de comandos, revisar que no incluyan datos de cuentas, facturación ni credenciales. Se actualizó la versión vigente sin reescribir el historial de Git.

## 11. Cierre de la prueba en contenedor (10 de diciembre, 12:07 CST)

La VM de la prueba en Docker se detuvo y conservó su disco. No se verificó ningún objeto de respaldo HANA antes del cierre. El siguiente intento está planteado con HANA nativo y Google Cloud Agent for SAP sin llave; ver [procedimiento de prueba en HANA nativo](backint-hana-nativo.md). El procedimiento no sustituye la verificación de SHINE, del backup ni de la restauración.

## 12. Respaldo real verificado en HANA nativo (10 de diciembre, 20:15 CST)

VM `hxe-sles` (HANA Express 2.0 SPS07, SID HXE, SYSTEMDB y tenant HXE), Google Cloud Agent for SAP 3.15, sin llave de servicio, con la cuenta adjunta de la VM y alcance `devstorage.read_write` sobre el bucket del POC.

### 12.1 Prueba directa de escritura y lectura

| Comprobación | Resultado |
| --- | --- |
| Objeto de diagnóstico | `diagnostico/adc-20261211T005814Z.txt`, 14 bytes, creado con `ifGenerationMatch=0` (sin sobrescribir nada) |
| Lectura autenticada del mismo objeto | HTTP 200, 14 bytes, contenido idéntico al escrito |
| Identidad usada | token de metadatos de la cuenta adjunta de la VM; sin llave de servicio y sin binding IAM adicional en el bucket |

### 12.2 Configuración aplicada

En el tenant HXE, `global.ini`, sección `[backup]`: `data_backup_parameter_file` = `/usr/sap/HXE/SYS/global/hdb/opt/backint/backint-gcs/params-poc-data.json`, el archivo que dejó `configurebackint`, con carpeta `hana-nativo` dentro del bucket. Se aplicó con `ALTER SYSTEM ALTER CONFIGURATION ('global.ini','DATABASE') SET ('backup','data_backup_parameter_file')` ejecutado en el tenant y se confirmó leyendo `m_inifile_contents`: capa DEFAULT vacía, capa FILE y capa DATABASE con la ruta.

### 12.3 Ejecución

Desde SYSTEMDB, con el alias de `hdbuserstore` que apunta al sistema:

```
BACKUP DATA FOR HXE USING BACKINT ('PISA_20261211_0215')
```

Resultado de `hdbsql`: `0 rows affected`, 30.18 s, de 20:14:49 a 20:15:18 CST.

### 12.4 Catálogo de HANA (tenant HXE)

| backup_id | entry_type_name | state_name |
| --- | --- | --- |
| 1796955288648 | complete data backup | successful |
| 1796955318767 | log backup | successful |

El segundo es el log backup automático posterior al respaldo de datos.

### 12.5 Objetos escritos en Cloud Storage

| Objeto | Bytes |
| --- | --- |
| `hana-nativo/HXE/usr/sap/HXE/SYS/global/hdb/backint/DB_HXE/PISA_20261211_0215_databackup_0_1/1796955289647.bak` | 159,744 |
| `hana-nativo/HXE/usr/sap/HXE/SYS/global/hdb/backint/DB_HXE/PISA_20261211_0215_databackup_2_1/1796955290938.bak` | 2,063,609,856 |

Total: 2,063,769,600 bytes (1.92 GiB) en 2 objetos. Nombres y tamaños se leyeron del bucket con la identidad autorizada, no se tomaron de la salida de HANA.

### 12.6 Lo que no está probado

Descarga y restauración. No se deducen del catálogo ni del listado de objetos. Tampoco se probó el respaldo del SYSTEMDB ni el uso de varios flujos en paralelo.

### 12.7 Limpieza

Se borraron los alias de `hdbuserstore` creados por esta prueba con la credencial anterior. No se cambiaron usuarios, contraseñas, SHINE ni XSA, y no se generó ninguna llave de servicio.

## 13. Descarga de los objetos del respaldo (10 de diciembre, 20:44 CST)

Prueba separada del respaldo: bajar los dos objetos y comprobar que llegan completos.

| Comprobación | Resultado |
| --- | --- |
| Descarga del objeto `..._databackup_0_1/1796955289647.bak` | HTTP 200, 159,744 bytes |
| Descarga del objeto `..._databackup_2_1/1796955290938.bak` | HTTP 200, 2,063,609,856 bytes |
| Tamaños contra el catálogo y el listado del bucket | Coinciden exactamente |
| Integridad | MD5 calculado en la VM y comparado con `md5Hash` del objeto en Cloud Storage: coincide en los dos |

Los MD5 no se transcriben aquí porque no aportan nada al lector; la comprobación se hizo archivo por archivo con `openssl md5 -binary` contra el valor que devuelve la API de Cloud Storage.

Con esto quedan cubiertos los criterios "Alcanzable" y "Descargado" del procedimiento. Falta la restauración.

## 14. Restauración en tenant de prueba: el paso de las llaves raíz (11 de diciembre, 01:10 a 01:40 CST)

La restauración del respaldo de HXE en un tenant nuevo (HX2) falló primero por configuración de Backint y después por cifrado. El segundo bloqueo no era una limitación: era un paso que no estaba en el plan.

Secuencia de errores y qué los resolvió:

| Error | Causa | Qué lo resolvió |
| --- | --- | --- |
| `parameters file must be provided` | Al tenant destino le faltaban las claves de Backint en su capa DATABASE | `data_backup_parameter_file`, `log_backup_parameter_file` y `catalog_backup_parameter_file` al mismo JSON, con `WITH RECONFIGURE`, verificado en `m_inifile_contents` |
| `448 ... Backup rootkey ... not found in key store` | El tenant destino tiene su propio keystore; la llave raíz del respaldo vive en el keystore de origen y no viaja con el respaldo | Exportar las llaves raíz de HXE a archivo, validarlas e importarlas en HX2 con `RECOVER ENCRYPTION ROOT KEYS ... FOR HX2` |

Después de la importación, `RECOVER DATA FOR HX2 USING BACKINT ('PISA_20261211_0215') CLEAR LOG` terminó sin error y el tenant quedó en `ACTIVE_STATUS = YES`. El detalle de las citas de SAP y de los comandos exactos está en `docs/restauracion-tenant-prueba.md`, secciones 10 a 12.

### 14.1 El hallazgo que importa para el diseño

El respaldo de las llaves raíz no va dentro del respaldo de datos y no puede ir a Cloud Storage por Backint: la sentencia `BACKUP ENCRYPTION ROOT KEYS` solo escribe en el sistema de archivos del servidor y no admite herramientas de terceros. Un respaldo cifrado sin ese archivo aparte no se puede restaurar en otra base, aunque los objetos estén completos y con MD5 correcto.

### 14.2 Custodia en la máquina de prueba

| Elemento | Ruta | Permisos |
| --- | --- | --- |
| Respaldo de llaves raíz de HXE (480 bytes) | `/usr/sap/HXE/home/rootkeys/rk_HXE_rootkeys` | `600`, dueño `hxeadm`, carpeta `700` |
| Contraseña del respaldo de llaves | `/usr/sap/HXE/home/rootkeys/rk.pw` | `600`, dueño `hxeadm` |

La contraseña también quedó guardada en la bóveda del usuario. No se transcribe en el repositorio.

Las dos mitades están en el mismo servidor. Eso alcanza para una restauración en otro tenant del mismo host, que es lo que se probó, pero no para una recuperación después de perder la VM: si se cae el servidor se pierden el archivo y la contraseña, y el respaldo cifrado del bucket queda ilegible. La Administration Guide 2.0.07, sección Back Up Root Keys (p. 510), lo pide explícito: "A backup of encryption root keys must be available at an external location to ensure recovery is possible in certain scenarios", y "Store both the root key backup and the password required to read it in a secure location. Losing the backup or the password may result in the database being unrecoverable."

### 14.3 Lo que no está probado

- Conteos de tablas y filas contra HXE. Tras la recuperación, HX2 tiene el catálogo de usuarios de HXE tal como estaba a las 20:15 del 10 de diciembre; las contraseñas se rotaron a las 22:25 de esa noche, así que ninguna credencial vigente abre el tenant (probado: SQLSTATE 28000). Comparar exigiría restaurar de nuevo con un usuario posterior a la rotación, y se descartó para no repetir trabajo. Queda fuera de alcance, no pendiente.
- Recuperación tras pérdida total del servidor. El material de llaves vive en el mismo host que la base, así que este POC no cubre ese escenario.
- Restauración del SYSTEMDB y recuperación con point-in-time. No se intentaron.

### 14.4 Limpieza

Se detuvo HX2 (queda detenido), se borró el alias `HX2KEY` de `hdbuserstore` y los archivos temporales que contenían la contraseña. No se modificó ni se rotó ninguna llave existente: solo se exportaron a archivo y se importaron en el tenant destino. El bucket quedó intacto con los dos objetos originales y su copia bajo la ruta `DB_HX2`.
