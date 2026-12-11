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
