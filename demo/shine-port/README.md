# Port del modelo de datos de SHINE (no es SHINE instalado)

El paquete HCO_DEMOCONTENT-1.205.0 (SAP-samples/hana-shine) es una *delivery unit*: su
contenido son artefactos de repositorio (CDS `.hdbdd`, `.hdbsequence`, `.hdbti`, xsjs/xsodata)
y el motor XS de este HANA Express está apagado, así que no se puede importar como SHINE.
Lo que hay aquí es un **port del modelo de datos**: el esquema, las tablas y las vistas
traducidas a SQL plano, y los CSV reales del paquete cargados en ellas.

## Contenido

- `shine_port.py` — generador: lee los `.hdbdd`, `.hdbsequence` y `.hdbti` del paquete y
  produce `shine_port.sql` y los CSV limpios.
- `shine_port.sql.gz` — SQL generado (esquema `SAP_HANA_DEMO`): 31 tablas columnares,
  3 vistas, 9 secuencias y 20.753 INSERT.
- `csv_limpios/` — los CSV del paquete sin la cabecera ni la cola de metadatos.

## Cómo se aplica

```
gunzip -c shine_port.sql.gz > /tmp/shine_port.sql
sudo docker cp /tmp/shine_port.sql hxe:/tmp/shine_port.sql
PW=$(cat /workspaces/.pisa/hana.pw)
sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -d HXE -u SYSTEM -p "$PW" \
     -x -a -C -I /tmp/shine_port.sql
```

El script empieza con `DROP SCHEMA "SAP_HANA_DEMO" CASCADE`, así que se puede repetir.

## Qué queda fuera y por qué

- **Asociaciones CDS**: se aplanan a columnas FK con los nombres que el propio paquete usa
  en sus CSV (`HISTORY.CREATEDBY.EMPLOYEEID`, `PARTNER.PARTNERID`, `VALIDITY.STARTDATE`, ...).
  No se crean constraints hacia otras tablas.
- **3 vistas** que navegan asociaciones y no solo columnas: `MD.BuyerView` (usa
  `ADDRESSES.CITY`), `PO.HeaderView` (`HISTORY.CREATEDBY.NAME.FIRST`) y `PO.POWorklistView`
  (`HEADER.PARTNER.PARTNERID`). Se pueden reescribir con JOIN si hacen falta.
- **Procedimientos** que dependen del repositorio (`_SYS_REPO`) y privilegios analíticos.
- **La app web de SHINE** (xsjs, xsodata, xsaccess, html) y el motor XS.
- `Util.DataGenerationTime` y `SeriesData`: son artefactos de generación de datos del paquete.
- `Util.SSCOOKIE`, `EPM.MapKeys`, `JobsDemo.*`, `MD.productLog`, `User.Details`: tablas
  creadas y vacías, porque el paquete no trae CSV para ellas.
