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
