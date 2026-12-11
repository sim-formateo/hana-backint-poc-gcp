# Restauración de prueba del respaldo Backint

Procedimiento para comprobar que el respaldo `PISA_20261211_0215` del tenant HXE se puede recuperar y que los datos quedan consistentes. Todavía no se ha ejecutado: el estado real se anota al final.

## 1. Regla de oro

El tenant HXE sostiene SHINE y tiene datos en uso. No se detiene, no se sobrescribe y no se toca en ningún paso de esta prueba. La recuperación va a un tenant nuevo, creado solo para la prueba, y se descarta al terminar.

## 2. Requisitos del procedimiento

Recuperar el respaldo de un tenant en otro tenant distinto es una copia de base de datos, no una recuperación en el mismo sitio. Según la documentación de SAP y los ejemplos publicados:

| Requisito | Detalle |
| --- | --- |
| Versión | HANA 2.0 SPS01 o superior. La instancia es HANA Express 2.0 SPS07, así que cumple. |
| Tenant destino | Tiene que existir y estar detenido antes de la recuperación. Se crea vacío con `CREATE DATABASE` y se detiene con `ALTER SYSTEM STOP DATABASE`. |
| Misma versión | El respaldo se recupera en la misma versión y plataforma en que se tomó. |
| Archivo de parámetros | El tenant destino necesita su propio `data_backup_parameter_file` apuntando al JSON de Backint. `CHECK ACCESS USING BACKINT` lo usa para leer del bucket. |
| Origen | Se indica con `USING SOURCE '<tenant_origen>@<SID>'`. El tenant origen sigue en línea y no se modifica. |
| Logs | `CLEAR LOG` recupera solo hasta el respaldo de datos, sin aplicar log backups posteriores. Es lo que corresponde a esta prueba. |

Sintaxis usada en los ejemplos publicados:

```
RECOVER DATABASE FOR <destino> UNTIL TIMESTAMP '<fecha_hora>' CLEAR LOG
  USING SOURCE '<origen>@<SID>' CHECK ACCESS USING BACKINT
```

## 3. Pasos previstos

1. Medir capacidad antes de crear nada: tipo de máquina, RAM libre, espacio en `/hana` y tenants existentes.
2. Crear el tenant de prueba vacío y detenerlo.
3. Escribir su `data_backup_parameter_file` con el JSON de Backint del POC.
4. Ejecutar `RECOVER DATABASE FOR <destino> ... CHECK ACCESS USING BACKINT` desde SYSTEMDB.
5. Arrancar el tenant restaurado y comparar datos con el origen: conteos de tablas del esquema de SHINE y alguna consulta de control. Un tenant que arranca no prueba que los datos estén completos.
6. Anotar el resultado y borrar el tenant de prueba.

## 4. Si no cabe en la máquina

Crear un segundo tenant consume memoria, y la recuperación consume disco y tiempo. Si la instancia no tiene margen, no se fuerza: se documenta qué falta y se comparan opciones con costo, la más barata primero. Cambiar el tipo de máquina se cobra por hora y requiere aprobación del usuario antes de aplicarlo.

## 5. Estado

Pendiente de ejecución. Esta sección se sustituye por el resultado real, con lo que se probó y lo que no.

## Fuentes

- [Recuperación de un tenant en otro tenant, ejemplo con `USING SOURCE`](https://documentation.commvault.com/11.42/commcell-console/sap_hana_multitenant_database_container_database_restore_to_different_tenant_database.html)
- [Recuperación por CLI, crear base nueva y detenerla antes de recuperar](https://learn.microsoft.com/en-us/azure/backup/tutorial-sap-hana-restore-cli)
- [Guía de operaciones de SAP HANA en Google Cloud](https://docs.cloud.google.com/sap/docs/sap-hana-operations-guide)

## 6. Mediciones y hallazgos (10 de diciembre, 20:40 CST)

| Dato | Valor medido |
| --- | --- |
| Memoria total | 31 GB, 14 GB en uso, 16 GB disponibles |
| Disco | un solo sistema de archivos, 150 GB con 62 GB libres; no hay montaje `/hana` separado |
| Descarga de los dos `.bak` | HTTP 200, 159,744 y 2,063,609,856 bytes, MD5 idéntico al del bucket |

El primer intento de crear el tenant con `CREATE DATABASE HX2` devolvió error de sintaxis en la posición 17. La causa está identificada en la documentación de SAP para HANA Express: la sentencia exige la contraseña del usuario SYSTEM del tenant nuevo.

```
CREATE DATABASE <nombre> SYSTEM USER PASSWORD <contraseña>
```

Ese es el comando correcto. La contraseña se pasa a `hdbsql` por archivo (`-I`), nunca como argumento de línea de comandos, y el archivo se borra al terminar.

## 7. Comando de recuperación preparado

Con el tenant destino creado y detenido, y su `data_backup_parameter_file` apuntando al JSON de Backint del POC:

```
RECOVER DATABASE FOR <destino> UNTIL TIMESTAMP '<fecha_hora>' CLEAR LOG
  USING SOURCE 'HXE@HXE' CHECK ACCESS USING BACKINT
```

Se ejecuta desde SYSTEMDB con un alias de `hdbuserstore` que apunte al sistema. El tenant HXE sigue en línea y no se modifica en ningún paso.

Pendiente antes de ejecutar: confirmar si el tenant nuevo hereda el archivo de parámetros o hay que escribirlo en su configuración, y con qué credencial se hace sin pasar contraseñas por la línea de comandos.

## 8. Intentos ejecutados (10 de diciembre, 21:15 a 21:35 CST)

El tenant de prueba `HX2` se creó, se detuvo y se le puso su archivo de parámetros de Backint. La recuperación no llegó a completarse y el tenant se borró al terminar la sesión, para no dejar residuos ni bloquear la rotación de la contraseña maestra.

| Intento | Sentencia | Resultado |
| --- | --- | --- |
| 1 | `RECOVER DATABASE FOR HX2 ... CLEAR LOG USING SOURCE 'HXE@HXE' CHECK ACCESS USING BACKINT` | Error 449: no encontró respaldo de catálogo en Backint para `DB_HX2`. La recuperación por catálogo no aplica: los catálogos de este POC van a archivo y el tenant nuevo no tiene ninguno. |
| 2 | `RECOVER DATA FOR HX2 USING BACKINT ('PISA_20261211_0215') CLEAR LOG` | Llegó a leer del bucket y falló con `Backint cannot find file '/usr/sap/HXE/SYS/global/hdb/backint/DB_HX2/PISA_20261211_0215_databackup_0_1'`. |

### Causa del segundo fallo

El agente de Backint arma el nombre del objeto en Cloud Storage con la ruta que le pasa HANA. En una recuperación, HANA usa el nombre del tenant destino (`DB_HX2`), no el del origen (`DB_HXE`), así que busca un objeto que no existe. El archivo de parámetros del agente solo admite `bucket`, `folder_prefix` y `log_to_cloud`; no hay opción para mapear el nombre de la base de origen.

### Salidas posibles

1. Copiar los objetos dentro del bucket a la ruta `DB_HX2` (copia del lado del servidor, bytes idénticos) y volver a recuperar. Rápido y reversible, pero la restauración usaría una copia reubicada y así hay que documentarlo.
2. Comprobar si otra versión del agente admite una ruta de origen configurable.

Ninguna de las dos se ejecutó todavía. La restauración sigue sin estar probada.

## 9. Comandos preparados para el siguiente intento

Copiar los dos objetos a la ruta del tenant destino dentro del mismo bucket, con copia del lado del servidor (no se descarga ni se vuelve a subir nada):

```
B=pisa-hana-backint-poc-backups
U=https://storage.googleapis.com
M=http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default
curl -fsS -H "Metadata-Flavor: Google" $M/token -o /tmp/tk.json
K=$(python3 -c "import json;print(json.load(open('/tmp/tk.json'))['access_token'])")
G(){ printf 'header = "Authorization: Bearer %s"\n' "$K" | curl -sSf -K - "$@"; }

# los nombres de objeto van con las barras codificadas como %2F
SRC1=hana-nativo%2FHXE%2Fusr%2Fsap%2FHXE%2FSYS%2Fglobal%2Fhdb%2Fbackint%2FDB_HXE%2FPISA_20261211_0215_databackup_0_1%2F1796955289647.bak
DST1=hana-nativo%2FHXE%2Fusr%2Fsap%2FHXE%2FSYS%2Fglobal%2Fhdb%2Fbackint%2FDB_HX2%2FPISA_20261211_0215_databackup_0_1%2F1796955289647.bak

G -X POST "$U/storage/v1/b/$B/o/$SRC1/rewriteTo/b/$B/o/$DST1"
```

El mismo par para `..._databackup_2_1/1796955290938.bak`. Conviene comprobar al final que los objetos nuevos tienen el mismo `md5Hash` que los originales.

Secuencia de recuperación, con el tenant destino creado y detenido:

```
CREATE DATABASE HX2 SYSTEM USER PASSWORD <contraseña>     # la contraseña va sin comillas, por archivo con hdbsql -I
ALTER SYSTEM STOP DATABASE HX2
# en HX2: data_backup_parameter_file = /usr/sap/HXE/SYS/global/hdb/opt/backint/backint-gcs/params-poc-data.json
RECOVER DATA FOR HX2 USING BACKINT ('PISA_20261211_0215') CLEAR LOG
```

Después: arrancar HX2, comparar conteos de tablas del esquema de SHINE contra HXE, borrar HX2 y, si se quiere dejar el bucket limpio, borrar los objetos copiados.

La restauración usaría una copia reubicada en el bucket, no el objeto original en su ruta. Los bytes son los mismos y la integridad ya se comprobó por MD5.

## 10. El bloqueo que quedaba: las llaves raíz del cifrado (11 de diciembre, 01:10 CST)

Con las tres claves de Backint puestas en la capa DATABASE de HX2, la recuperación dejó de fallar por configuración y llegó hasta Backint: el agente leyó los objetos del bucket. Se detuvo al descifrar:

```
* 448: recovery could not be completed: [110162] Backup rootkey 3b8942ef2515347f36e3e72d0484adc90c9edff7e74f5c13c827b0b7b6b821 is required for decryption of backup files, but not found in key store. Please make sure you have provided the necessary keys before recovery., [30103] No root key matching hash:3b8942ef..., [110512] Backint reported 'BACKINT recovery job info .../DB_HX2/PISA_20261211_0215_databackup_0_1 failed with error code ERROR' in communication file.
```

Diagnóstico: la llave existe. `SYS.ENCRYPTION_ROOT_KEYS` la muestra ACTIVE en HXE y en SYSTEMDB, con ese mismo hash. Lo que pasa es que el tenant destino tiene su propio keystore: consultada desde HX2, la vista devuelve dos llaves PERSISTENCE y dos BACKUP propias, ninguna es la del respaldo.

Qué dice SAP, con la cita de cada punto:

- `SYS.ENCRYPTION_ROOT_KEYS`, columna IN_BACKUP: "Displays whether root key has been previously backed up: TRUE/FALSE" (SAP HANA SQL Reference Guide 2.0.07, System Views Reference). En HXE esa llave tenía IN_BACKUP = FALSE: nunca se había respaldado como llave raíz.
- Administration Guide 2.0.07, 9.3.1.4.2 Back Up Root Keys (p. 510): "After you have generated or activated new encryption root keys or created a new tenant database with new root keys, you must back up all root keys."
- Misma guía, nota sobre SSFS antes de recuperar: "In regular backup and recovery scenarios, the SSFS must always be restored from a recent root key backup before a database recovery, unless ... You are performing a recovery into the same database from which the backup was taken, and the database's secure store is intact and contains the latest root key changes."
- SQL Reference 2.0.07, BACKUP ENCRYPTION ROOT KEYS (p. 718): "This statement can only be used to create encryption root key or LSS backups in the file system. Use with third-party backup tools is not supported."
- SAP HANA Tenant Databases 2.0.08 (p. 117 y 125): las llaves raíz no se copian con el tenant ("Copy: No") y "When a tenant database is copied, all encryption root keys in the tenant database in the target system are different to those in the tenant database of the source system."

Consecuencia para este POC: el respaldo de las llaves raíz no viaja dentro del respaldo de datos y no puede ir a GCS por Backint. Es un archivo aparte, en el sistema de archivos del servidor, y hay que custodiarlo junto con su contraseña. Sin ese archivo, un respaldo cifrado no se puede restaurar en otra base.

## 11. Export e import de las llaves (11 de diciembre, 01:20 a 01:29 CST)

Pasos ejecutados en la instancia, sobre la base HXE (DBID 3):

1. Contraseña del respaldo de llaves, ejecutada dentro de la propia base HXE:

   ```
   ALTER SYSTEM SET ENCRYPTION ROOT KEYS BACKUP PASSWORD <contraseña>
   ```

   Nota de versión: en esta instalación el valor va SIN comillas y tiene que ser un identificador válido (letras y dígitos). Con comillas, o con un carácter especial dentro del valor, devuelve `257: sql syntax error ... incorrect syntax near`.

2. Export con hdbnsutil, como usuario hxeadm:

   ```
   /usr/sap/HXE/HDB90/exe/hdbnsutil -backupRootKeys <archivo> --dbid=3 --type=BACKUP
   ```

   Salida: `Exporting root key backup for database HXE (DBID: 3) ... done.` El archivo resultante son 480 bytes.

3. Validación antes de usarlo:

   ```
   hdbnsutil -validateRootKeysBackup <archivo> --password=<contraseña>
   ```

   Salida: `Successfully validated SSFS backup file <archivo>`.

4. Importación en el tenant destino, desde SYSTEMDB y con HX2 detenido:

   ```
   RECOVER ENCRYPTION ROOT KEYS BACKUP FOR HX2 USING FILE ('<ruta>','<prefijo>') PASSWORD <contraseña>
   ```

   Detalle que costó un intento: la recuperación busca el archivo como `<prefijo>_rootkeys`, sin el nombre de la base. Con el prefijo `rk` el archivo tiene que estar en `<ruta>/rk_rootkeys`. La sentencia agrega las llaves, no reemplaza las existentes, y exige el tenant destino detenido.

## 12. Recuperación completada en un tenant del mismo host (11 de diciembre, 01:32 CST)

Con las llaves ya en el keystore de HX2, se detuvo el tenant y se repitió el mismo comando que antes fallaba:

```
RECOVER DATA FOR HX2 USING BACKINT ('PISA_20261211_0215') CLEAR LOG
```

Terminó sin error. Estado inmediatamente después:

```
DATABASE_NAME,ACTIVE_STATUS
"SYSTEMDB","YES"
"HXE","YES"
"HX2","YES"
```

El tenant queda en YES porque la recuperación terminó y lo arrancó. Ese es el cambio verificable respecto del intento anterior, que moría en el error 448.

### 12.1 Alcance exacto de lo probado

Probado: el respaldo se escribió por Backint a Cloud Storage; los objetos se descargaron con MD5 idéntico al del bucket; se copiaron a la ruta que espera el tenant destino; el tenant destino se creó, se detuvo, recibió las tres claves de Backint y las llaves raíz del origen; y la recuperación terminó con el tenant activo en el mismo servidor.

No probado: los conteos de datos contra HXE (ver sección 13) y la recuperación después de perder el servidor completo. Este segundo punto no es un detalle menor. El respaldo de las llaves raíz y la contraseña para leerlo quedaron en el mismo host, en `/usr/sap/HXE/home/rootkeys/`. Si se pierde el servidor se pierden las dos mitades, y el respaldo cifrado que está en Cloud Storage queda ilegible aunque los objetos estén completos.

SAP lo plantea como requisito en la Administration Guide 2.0.07, sección Back Up Root Keys (p. 510): "A backup of encryption root keys must be available at an external location to ensure recovery is possible in certain scenarios", y advierte: "Store both the root key backup and the password required to read it in a secure location. Losing the backup or the password may result in the database being unrecoverable."

En resumen: lo que este POC prueba es una restauración en otro tenant del mismo servidor. Una recuperación real ante pérdida del host exige que el archivo de llaves viva fuera de la VM y que la contraseña esté en un lugar distinto del archivo.

## 13. Lo que queda abierto

- Conteos de tablas y filas contra HXE. Al recuperar el respaldo de HXE en HX2, el tenant destino queda con los usuarios de HXE: el usuario SYSTEM que se había creado para HX2 ya no existe y el login falla con SQLSTATE 28000. Comparar conteos requiere un usuario de HXE, que este POC no tiene y no modifica. Queda como verificación pendiente, no como resultado.
- Custodia fuera del host. Hoy el archivo de llaves raíz y su contraseña están en el mismo servidor que la base de datos, que es justo lo que la guía de SAP pide evitar. Mover el archivo a un destino externo, por ejemplo el bucket, dejando la contraseña solo en la bóveda, está pendiente de decisión.
- Restauración del SYSTEMDB y recuperación a un punto en el tiempo. No se intentaron.

### 13.1 Por qué no hay comparación de conteos

No es un olvido ni una prueba que quedó a medias por descuido. El tenant HX2 es la imagen del respaldo del 10 de diciembre a las 20:15, y esa misma noche, alrededor de las 22:25, se rotaron las contraseñas de HANA. El catálogo de usuarios de HX2 es el anterior a la rotación, así que ninguna credencial vigente abre ese tenant: se probó con el alias de HXE apuntando a HX2 y responde `SQLSTATE: 28000`. Crear un usuario de solo lectura hoy en HXE tampoco sirve, porque ese usuario no existiría en HX2.

Comparar conteos exigiría restaurar otra vez en un tenant nuevo con un usuario posterior a la rotación. Se descartó por decisión del usuario, para no repetir un trabajo que ya se hizo. La evidencia de la restauración es el arranque del tenant, que es lo que el proceso de HANA deja ver cuando la recuperación termina.
