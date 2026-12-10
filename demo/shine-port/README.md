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

## Intento de instalación real (10 dic 2026, ambiente del hub)

Instrucción del usuario: "pon la herramienta de importación, el shine debe estar
instalado y respaldándose". Resultado medido en el Codespace (HANA Express
2.00.089.06, contenedor `hxe`):

- **No hay `hdbalm`**, que es la herramienta que importa delivery units (SAP HANA ALM,
  SPS09+). `hdbalm --version` → `hdbalm: command not found`; búsqueda en todo el
  contenedor: no hay `hdbalm`, ni `hdbsetup`, ni `hdblcm`. Sí hay `SAPCAR` y
  `hdbxsengine`. `hdbsetup` y `hdblcm` son instaladores del software de HANA, no
  importan un DU, así que ni teniéndolos se resolvería.
- **No hay runtime XS Advanced**: los servicios activos son indexserver, daemon,
  nameserver, preprocessor, webdispatcher y compileserver. El manifest del paquete
  dice `ach = HAN-AS-XSA-SHN`, o sea que el DU necesita XSA para desplegar los
  `.hdbdd`, xsjs y xsodata.
- **Recursos**: 4 CPU, 15 GB de RAM (7 GB libres con HANA corriendo), 20 GB libres en
  `/`, 101 GB en `/tmp`, contenedor de HANA sin límite de memoria ni de CPU. Un
  runtime XSA aparte pide cuenta S-user de SAP para descargarlo y más memoria libre
  de la que hay.

Conclusión: la instalación real de SHINE **no es posible con esta imagen**, y no por
falta de recursos solamente, sino porque falta la herramienta de importación y el
motor de aplicaciones. El entregable en el hub sigue siendo este port del modelo de
datos, rotulado como port. La instalación real va en la VM del POC, que tiene otro
tamaño y motor completo.

El esquema de este port vive dentro del contenedor de HANA, que se recrea en cada
arranque del Codespace (su volumen está en `/tmp`). Desde el 10 dic el bootstrap
detecta que el esquema no está y lo recarga solo desde `shine_port.sql.gz` (unos
100 s, se ve en `/workspaces/.pisa/boot.log`).
