---
title: "Requerimiento: destinos de respaldo y réplica (mirror) en la consola del ambiente PISA"
subtitle: "Documento de requerimientos · versión 1.0"
date: "9 de diciembre de 2026"
---

# Datos del documento

| Dato | Valor |
|:-----------------|:------------------------------------------------------------|
| Fecha | 9 de diciembre de 2026 |
| Solicitante y autor | José Luis Paredes Camarena |
| Ambiente | PISA · Codespace `pisa-hana-real` (SAP HANA Express, tenant HXE) |
| Repositorio | `sim-formateo/hana-backint-poc-gcp` |
| Revisado contra | commit `05a8a12` (9 de diciembre de 2026, 22:55 CST) |
| Alcance | Requerimiento de destinos de respaldo y réplica (mirror) en la consola |

# Índice

- [1. Resumen](#1-resumen)
- [2. Contexto](#2-contexto)
  - [2.1 Qué es el ambiente PISA](#21-qué-es-el-ambiente-pisa)
  - [2.2 Qué es la consola](#22-qué-es-la-consola)
  - [2.3 Qué problema resuelve](#23-qué-problema-resuelve)
- [3. La necesidad, en mis palabras](#3-la-necesidad-en-mis-palabras)
- [4. Requerimientos](#4-requerimientos)
  - [R1. Destino principal real y visible](#r1-destino-principal-real-y-visible)
  - [R2. Estado del destino comprobado sin credenciales](#r2-estado-del-destino-comprobado-sin-credenciales)
  - [R3. Acceso: listar los respaldos del bucket desde la consola](#r3-acceso-listar-los-respaldos-del-bucket-desde-la-consola)
  - [R4. Acceso: descargar un respaldo desde la consola](#r4-acceso-descargar-un-respaldo-desde-la-consola)
  - [R5. Réplica (mirror) configurable a un segundo destino](#r5-réplica-mirror-configurable-a-un-segundo-destino)
  - [R6. Estado honesto de cada destino y prueba de conexión](#r6-estado-honesto-de-cada-destino-y-prueba-de-conexión)
- [5. Estado actual](#5-estado-actual)
- [6. Restricciones](#6-restricciones)
- [7. Cómo se comprueba cada requerimiento](#7-cómo-se-comprueba-cada-requerimiento)
- [8. Fuera de alcance](#8-fuera-de-alcance)
- [9. Decisiones abiertas](#9-decisiones-abiertas)
- [10. Glosario](#10-glosario)
- [11. Referencias](#11-referencias)

# 1. Resumen

Este documento fija, como requerimiento, lo que necesito de la consola de respaldos del ambiente PISA: que muestre la ruta real de los respaldos, que me dé acceso a ellos desde la propia consola y que se pueda configurar la réplica (mirror) de lo que llega al bucket de Google hacia un segundo repositorio: Amazon S3, Azure, Google Drive, SSH/SFTP o FTP.

Está escrito sobre el estado real del código al 9 de diciembre de 2026 (commit `05a8a12` de la rama principal del repositorio `sim-formateo/hana-backint-poc-gcp`; el destino real entró en el commit `3d838c7`). Cada afirmación de estado se apoya en un archivo y una línea, o en un commit; lo que no pude comprobar aparece como no verificado.

# 2. Contexto

## 2.1 Qué es el ambiente PISA

El ambiente PISA es una prueba de concepto de respaldo de SAP HANA hacia Google Cloud Storage usando Backint, la interfaz de respaldo de HANA. Corre dentro de un Codespace de GitHub, con cuatro núcleos y 16 GB de memoria (`.devcontainer/devcontainer.json`), y levanta cuatro piezas: SAP HANA Express con el tenant `HXE`, dos destinos locales (un servidor SFTP y un almacén compatible con S3), la API de la consola y una aplicación de ejemplo que lee datos con forma de ERP (3.0 millones de partidas en `ACDOCA`, 1.5 millones de movimientos en `MSEG`, 0.8 millones de posiciones en `VBAP`; `README.md` y `demo/seed.sql`).

El respaldo que se quiere demostrar va a un bucket real de Google Cloud, `gs://pisa-hana-backint-poc-backups`, en `us-central1`, con retención de un día (la bitácora lo describe en `docs/bitacora-gcp.md`, sección 4).

## 2.2 Qué es la consola

La consola es una aplicación web servida por la propia API (`api/server.py` sirve `ui/index.html`). Tiene inicio de sesión con contraseña y tres roles que se aplican en el servidor: Administrador, Operador y Auditor (`api/server.py:16-17` y `234-243`). Sus pantallas son Resumen, Respaldos, Programación y política, Destinos, Restaurar y validar, Sistema S/4HANA, Usuarios y roles, y Auditoría (`ui/index.html:55`).

## 2.3 Qué problema resuelve

Sin la consola, revisar un respaldo obliga a entrar por SSH a la máquina, ejecutar `hdbsql` a mano y buscar los archivos en el almacén. La consola reúne en un solo lugar cuatro cosas: lanzar el respaldo, ver si llegó a sus destinos y con qué integridad, probar que se puede restaurar, y dejar registro de quién hizo qué. El valor está en que una persona que no conoce HANA pueda responder tres preguntas sin ayuda: ¿hay respaldo?, ¿está completo?, ¿se puede recuperar?

# 3. La necesidad, en mis palabras

El 9 de diciembre de 2026 escribí, por WhatsApp:

> Necesito que integres en el sistema la ruta de los respaldos y acceso y ya debe estar el shine.

Y al aclarar el alcance:

> Ambos y que pueda configurarse si quiero que el respaldo del bucket aga mirror en otro repositorio cloud Amazon, Azure, Incluso Drive, SSH o FTP.

Traducido a lo que quiero ver en la consola: que la pestaña Destinos deje de mostrar rutas de ejemplo y muestre el bucket real con su estado; que desde ahí pueda listar y bajar los respaldos que están en ese bucket; y que pueda dar de alta un segundo destino, del tipo que yo elija, para que lo que llega al bucket se copie ahí solo.

# 4. Requerimientos

Los seis requerimientos siguientes son los que se derivan de esa necesidad. Cada uno trae su criterio de aceptación y el estado que guarda hoy en el código.

## R1. Destino principal real y visible

**Qué pido.** Que la pestaña Destinos muestre el bucket real del POC como destino principal, con su ruta completa, su región, su política de inmutabilidad y su estado. Ningún renglón de ejemplo.

**Criterio de aceptación.** Con una sesión que tenga el permiso `dest` (hoy solo Administrador), la tabla de Destinos muestra `gs://pisa-hana-backint-poc-backups (us-central1)` y el estado que llega del servidor, no un valor escrito en la página. Se comprueba abriendo la pestaña y leyendo la respuesta de `GET /api/state`, campo `dests[0]`.

**Estado: cumple.** El nombre del bucket es una constante configurable en `api/server.py:130`; la entrada del destino principal se arma en `api/server.py:166-168`; la tabla la dibuja `ui/index.html:72` y los datos se mapean desde el servidor en `ui/index.html:103`. Entró en el commit `3d838c7`.

## R2. Estado del destino comprobado sin credenciales

**Qué pido.** Mientras la consola no tenga una llave de Google, que el estado del bucket se obtenga con una consulta que no use credenciales, y que distinga al menos tres casos: existe y es privado, no existe, sin respuesta.

**Criterio de aceptación.** La consulta devuelve uno de esos valores, se refresca con un máximo de 60 segundos de caché y se ve en la tabla de Destinos.

**Estado: cumple como indicio, no como prueba.** La función `gcs_estado()` está en `api/server.py:134-159`: pide la URL del bucket y traduce 403 a "Existe y es privado", 404 a "No existe", 200 a "Responde sin credenciales" y un fallo de red a "Sin respuesta"; la caché de 60 segundos está en `api/server.py:138-139` y `158`.

**Limitación que hay que decir.** Un 403 no distingue por sí solo entre "no tengo permiso" y "no existe". El 9 de diciembre de 2026 a las 22:53 consulté la URL del bucket sin credenciales y respondió 403; la API JSON de Google respondió 401 con el texto "Anonymous caller does not have storage.objects.list access … (or it may not exist)". Por eso R2 sirve para dar un indicio, y la prueba de existencia es R3, que lista objetos con una llave.

## R3. Acceso: listar los respaldos del bucket desde la consola

**Qué pido.** Que la consola liste los objetos del bucket real: nombre, fecha, tamaño y clase de almacenamiento, agrupados por respaldo. Sin llave configurada, la vista debe decir "sin configurar" y no mostrar filas inventadas.

**Criterio de aceptación.** Con la llave cargada, una sesión de Administrador o Auditor abre la vista de contenido del bucket y la lista coincide, en número y en nombres, con lo que devuelve la consola de Google o `gcloud storage ls gs://pisa-hana-backint-poc-backups`. Sin llave, la vista muestra "sin configurar".

**Estado: no existe.** No hay punto de entrada: `do_GET` en `api/server.py:213-226` solo atiende `/app`, `/api/health`, `/api/state` y los archivos de `ui/`. El propio código lo advierte en el comentario de `api/server.py:135-136`: "No lista ni descarga objetos: para eso hace falta un acceso a Google Cloud que la consola no tiene". No verifiqué el contenido del bucket, porque al cierre de este documento no hay llave en la consola.

## R4. Acceso: descargar un respaldo desde la consola

**Qué pido.** Que desde la consola pueda bajar los archivos de un respaldo y que la consola verifique la integridad de lo bajado contra el manifiesto SHA-256 que ya guarda al respaldar.

**Criterio de aceptación.** Se descarga un respaldo de prueba; la consola calcula el SHA-256 de cada archivo bajado, lo compara con el manifiesto del respaldo y muestra "íntegro" o "diferencia detectada". Sin llave, la acción aparece como "sin configurar".

**Estado: no existe.** No hay botón ni punto de entrada de descarga: el detalle de un respaldo en `ui/index.html:83` solo ofrece "Cerrar", y la API no expone ninguna ruta de descarga en `api/server.py:213-226`. Lo que sí existe es el manifiesto y el cálculo: `sha()` en `api/server.py:54-59` y el manifiesto guardado por respaldo en `api/server.py:96-103`.

## R5. Réplica (mirror) configurable a un segundo destino

**Qué pido.** Que desde la consola pueda configurar un destino secundario al que se replique lo que llega al bucket de Google, y que los tipos cubiertos sean cinco: Amazon S3, Azure Blob Storage, Google Drive, SSH/SFTP y FTP. La configuración debe vivir fuera del código y sobrevivir a un reinicio del ambiente.

**Criterio de aceptación.** Se da de alta un destino de cada uno de los cinco tipos desde la consola. Cada uno queda en "sin configurar" hasta recibir sus credenciales; al probarlo, la consola reporta éxito o el error real del proveedor; y un objeto nuevo en el bucket aparece en el destino secundario dentro del intervalo que se configure.

**Estado: no existe como mirror.** Lo que hay es una copia fija a dos destinos locales, escrita en el código y ejecutada dentro del mismo respaldo: `rclone copy` a SFTP y a S3 en `api/server.py:91-98`, con las conexiones definidas en `api/server.py:45-47` (`r_sftp`) y `50-51` (`r_s3`), y las credenciales generadas por `demo/bootstrap.sh:48-51`. Esos dos destinos son contenedores dentro del mismo Codespace, no repositorios externos, y el `README.md` lo dice con esas palabras.

No hay Azure, Drive ni FTP en el código: la búsqueda de "azure", "blob", "ftp", "mirror" y "replica" en el repositorio no devuelve código, solo la nota de diseño de `ui/index.html:72` ("Tipos soportados por el diseño: SFTP/FTP, Amazon S3, Google Cloud Storage, OneDrive y otros vía rclone"), que describe una intención y no una función.

En modo real, además, el alta de destinos está deshabilitada: el botón "Agregar destino" responde con un aviso de que llegará "en la siguiente fase" (`ui/index.html:115`), y el botón "Probar" de cada renglón no ejecuta nada (`ui/index.html:116`, `testDest=function(){}`).

## R6. Estado honesto de cada destino y prueba de conexión

**Qué pido.** Que cada destino muestre una de tres situaciones: sin configurar, configurado y probado, o error con su motivo. Que nada aparezca como conectado si no se probó, y que la prueba quede en la auditoría con fecha y usuario.

**Criterio de aceptación.** Un destino sin credenciales dice "sin configurar". Un destino con credenciales inválidas dice "error" y muestra el motivo que devolvió el proveedor. Cada prueba queda registrada en la pestaña Auditoría con usuario y hora.

**Estado: parcial, y hoy incumple en el modo real.** Los estados de los dos destinos secundarios son cadenas fijas en el servidor: `"st": "Conectado"` en `api/server.py:169-172`, sin ninguna comprobación en vivo. La auditoría registra inicio de sesión, respaldos y validaciones (`api/server.py:31-33`, `74`, `106`, `126`), pero no pruebas de destino.

# 5. Estado actual

## 5.1 Lo que ya funciona

- Inicio de sesión con contraseña cifrada (scrypt) y tres roles aplicados en el servidor (`api/server.py:16-17` y `234-243`; `api/users.json` guarda solo sales y hashes).
- Respaldo real de HANA a archivo y copia a los dos destinos locales con verificación por `rclone check` y SHA-256 (`api/server.py:70-106`).
- Validación de restauración de prueba en cuatro pasos, incluido `hdbbackupcheck` (`api/server.py:109-127`).
- Destino principal con el bucket real y su estado sin credenciales (`api/server.py:130-172`, commit `3d838c7`).
- La aplicación de ejemplo servida detrás de la consola en `/app` (`api/server.py:200-215`).

## 5.2 Lo que está a medias

- El estado de los destinos secundarios es un texto fijo, no una prueba (`api/server.py:169-172`).
- El botón "Probar" de la pestaña Destinos no hace nada en modo real (`ui/index.html:116`).
- El estado del bucket principal distingue existencia y privacidad, pero no contenido (ver la limitación de R2).

## 5.3 Lo que no existe

- Listar los objetos del bucket desde la consola (R3).
- Descargar un respaldo desde la consola (R4).
- El mirror configurable y los cinco tipos que pedí (R5).
- El alta de destinos desde la interfaz en modo real (R5).

## 5.4 Lo que no pude verificar

- **El contenido del bucket.** Sin llave no se puede listar; la consulta anónima solo devuelve 403.
- **El respaldo por Backint al bucket.** El repositorio documenta el fallo y su diagnóstico (`docs/bitacora-gcp.md`, secciones 7 y 8; commits `82bbff6`, `c14e61e` y `c992498`), y el `README.md` dice que el guion hacia Google Cloud Storage "no se ha corrido de punta a punta". No consta en el repositorio una corrida completa exitosa.
- **La llave de servicio.** Al cierre de este documento estaba en trámite; no verifico si existe ni cómo quedó guardada.

# 6. Restricciones

Estas condiciones no se negocian en ninguna de las etapas.

- **Ninguna credencial en el documento, el repositorio, la bitácora ni las capturas.** Es una regla que ya está escrita en el proyecto: `config.env.example` pide no subir `config.env` ni contraseñas a GitHub, y `docs/bitacora-gcp.md` declara que no se registran contraseñas, códigos ni claves.
- **Las credenciales de los destinos secundarios se capturan por el gestor seguro, no por chat ni en archivos del repositorio.** La consola debe estar lista para recibirlas por ahí.
- **La llave de Google es de solo lectura y acotada.** Permiso de lectura de objetos sobre el bucket del POC, no sobre el proyecto; se revoca al terminar la prueba de concepto.
- **Lo que no tenga credenciales se muestra "sin configurar".** No se declara funcionando nada que no se haya probado, y una prueba fallida se muestra como error con su motivo.
- **El bucket de Google sigue siendo el destino principal.** El mirror es una copia adicional, no un sustituto del respaldo.
- **Los secretos del ambiente viven fuera del repositorio.** Hoy las contraseñas de HANA, SFTP y S3 se generan al arrancar y se guardan en el directorio de trabajo del ambiente (`demo/bootstrap.sh:48-51`), no en el repositorio.

# 7. Cómo se comprueba cada requerimiento

| Requerimiento | Cómo se comprueba | Evidencia al 9 dic 2026 |
|:--------------------|:----------------------------------|:----------------------------------|
| R1 Destino real visible | Abrir Destinos con un usuario Administrador y leer `dests[0]` de `GET /api/state` | `api/server.py:130` y `166-168`; `ui/index.html:72`; commit `3d838c7` |
| R2 Estado sin credenciales | Consultar la URL del bucket sin credenciales y comparar con el texto que muestra la consola | `api/server.py:134-159`; consulta del 9 dic 22:53: HTTP 403 |
| R3 Listado del bucket | Comparar la lista de la consola con `gcloud storage ls gs://pisa-hana-backint-poc-backups` | No existe: `api/server.py:213-226` no tiene ruta de listado |
| R4 Descarga con integridad | Bajar un respaldo, recalcular SHA-256 y comparar con el manifiesto | No existe ruta de descarga; el manifiesto sí existe en `api/server.py:96-103` |
| R5 Mirror de cinco tipos | Dar de alta un destino de cada tipo, probarlo y ver un objeto replicado | No existe: copia fija en `api/server.py:91-98`; alta deshabilitada en `ui/index.html:115` |
| R6 Estado y prueba por destino | Provocar un error de credenciales y ver que la consola lo reporte y lo audite | Parcial: estados fijos en `api/server.py:169-172`; auditoría sin pruebas de destino |

Ningún criterio de esta tabla depende de una captura de pantalla: todos se pueden ejecutar en el ambiente y dejar el resultado en la pestaña Auditoría.

# 8. Fuera de alcance

- **Restauración a productivo.** La consola registra la solicitud y la aprobación de un Administrador, y lo dice de forma explícita: "solo registro; no se ejecuta en productivo" (`api/server.py:257-265`).
- **SSO real, S/4HANA instalado y escritorio gráfico.** El `README.md` los declara simulados o no incluidos; la pantalla de Sistema S/4HANA muestra datos de ejemplo.
- **Instalación del contenido de demostración SHINE.** Lo pedí en el mismo mensaje, pero es un frente aparte: va después del respaldo y de los destinos, y se atiende por separado.
- **Cifrado con llave propia y retención configurable desde la consola.** Hoy la retención es una política del bucket y se muestra, no se edita.
- **Rotación automática de llaves y separación de funciones por destino.** El permiso `dest` hoy lo tiene un solo rol (`api/server.py:16`).
- **Alta disponibilidad, multi-región y estimaciones de costo.** Este documento no incluye cifras.

# 9. Decisiones abiertas

1. **Cómo llega la llave al ambiente.** Un secreto del Codespace es lo más simple; una cuenta de servicio adjunta a una máquina virtual evita tener un archivo de llave descargable, como ya se plantea para la VM del POC en el `README.md`.
2. **Quién puede configurar el mirror.** Hoy el permiso `dest` es exclusivo del rol Administrador; conviene decidir si el Operador puede probar destinos sin poder cambiarlos.
3. **Cuándo se replica.** Al terminar cada respaldo, o por barrido periódico sobre el bucket. La primera opción reacciona antes; la segunda también cubre objetos que lleguen por otra vía.
4. **FTP.** Recomiendo no ofrecer FTP sin cifrado: manda usuario y contraseña en claro. Si se requiere el tipo, que sea FTPS o SFTP.
5. **Qué se replica.** Solo los archivos de datos, o también los de log y el catálogo de respaldos.

# 10. Glosario

- **Bucket:** contenedor de objetos en Google Cloud Storage. Aquí, `gs://pisa-hana-backint-poc-backups`.
- **Backint:** interfaz de SAP HANA para delegar el respaldo a un programa externo. El del POC es el agente de Google Cloud.
- **Mirror (réplica):** copia automática de lo que llega a un destino hacia otro distinto, para no depender de un solo proveedor.
- **rclone:** programa de línea de comandos que copia archivos entre almacenes distintos (S3, Azure, Drive, SFTP, FTP y otros) y que ya se usa en el ambiente (`demo/bootstrap.sh:60`).
- **Codespace:** máquina de desarrollo en la nube de GitHub donde corre el ambiente.
- **Llave de servicio:** credencial de una cuenta de servicio de Google que permite a un programa leer o escribir recursos del proyecto.
- **Object Lock / retención:** candado que impide borrar o sobrescribir objetos durante un plazo, incluso con permisos de administrador.

# 11. Referencias

- Repositorio: `sim-formateo/hana-backint-poc-gcp`, rama principal, commit `05a8a129960bc3f145dced1da980acbf5f41df65` (9 de diciembre de 2026, 22:55, hora de Ciudad de México). Las referencias archivo:línea corresponden al árbol de ese commit; el repositorio está en desarrollo activo y las líneas pueden moverse en commits posteriores.
- Commits citados: `05a8a12` (la consola pide el estado sin cachés intermedias), `6e6da78` (la consola resuelve la API bajo el prefijo desde donde se sirve), `3d838c7` (destino principal real), `82bbff6`, `c14e61e`, `c992498` (correcciones del agente Backint), `73fed2e` (arranque automático y puertos), `290d37e` (aplicación de ejemplo en `/app`).
- Archivos: `api/server.py`, `ui/index.html`, `demo/bootstrap.sh`, `README.md`, `config.env.example`, `docs/bitacora-gcp.md`.
- Mensajes del solicitante: WhatsApp, 9 de diciembre de 2026, 22:49 y 22:51 (hora de Ciudad de México).

Elaborado por José Luis Paredes Camarena  
luis_isec@hotmail.com
