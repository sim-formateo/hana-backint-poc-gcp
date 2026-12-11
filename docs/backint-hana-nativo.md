# Prueba de Backint con SAP HANA nativo en Google Cloud

**Estado:** procedimiento preparado; aún no ejecutado de punta a punta. No acredita respaldo, restauración ni instalación de SHINE. Aplica al entorno de prueba, no a un sistema productivo.

## 1. Antes de tocar HANA

- Confirmar que la instalación terminó y que el equipo entregó la VM para pruebas. Registrar versión de HANA, SID, número de instancia, nombre exacto del tenant, estado del servicio y ubicación efectiva de `hdbbackint`. No reutilizar los valores del contenedor anterior.
- Si la prueba debe incluir SHINE, comprobar que la unidad de entrega está instalada y que el esquema del tenant tiene datos. Registrar tablas y conteos antes del backup. Si solo se cargó un CSV, anotarlo como carga de datos de ejemplo, no como SHINE instalado.
- Revisar el RPM `google-cloud-sap-agent` y su servicio `systemd`. Las imágenes recientes de SLES for SAP pueden traer el agente; comprobar qué versión quedó instalada y consultar la guía oficial para actualizarla si hace falta.

## 2. Identidades y destino

Para Backint, usar Application Default Credentials de la cuenta de servicio adjunta a la VM, sin una llave JSON. Usar una cuenta dedicada para el POC con `roles/storage.objectAdmin` solo sobre el bucket de respaldos, como indica Google para backup y recovery. No ampliar el permiso al proyecto. Para la consola, usar otra identidad con `roles/storage.objectViewer` solo sobre ese bucket. En esta VM no se necesita federación para obtener credenciales: la identidad adjunta ya entrega credenciales temporales. Si hay que sustituir la cuenta adjunta, coordinar el apagado y reinicio; no interrumpir una instalación ni un respaldo.

Verificar con esa identidad el listado autenticado del bucket y registrar qué objetos existen antes de iniciar. Un HTTP 403 anónimo no es una prueba de acceso. Los objetos de evidencia del POC no cuentan como respaldos.

## 3. Configurar y ejecutar una copia de datos

1. Ejecutar `google_cloud_sap_agent installbackint` desde el entorno del administrador HANA. Confirmar que la ruta que invoca HANA ejecuta Google Cloud Agent for SAP, no el JAR legacy, y comprobar que el usuario HANA puede leer la configuración y escribir sus logs. No usar `chmod 777`.
2. Configurar el archivo de parámetros de **datos** con `google_cloud_sap_agent configurebackint`. Ejemplo de valores a validar para este POC:

   ```json
   {
     "bucket": "pisa-hana-backint-poc-backups",
     "folder_prefix": "hana-nativo",
     "parallel_streams": 1,
     "xml_multipart_upload": false,
     "log_to_cloud": false
   }
   ```

   Mantener el prefijo durante backup y recovery. La prueba inicial usa una corriente y no usa multipart; no desactivar la retención del bucket para que funcione. Revisar el diagnóstico `status -f=backint -b=<ruta-del-JSON>` y guardar el primer error exacto si falla.
3. Guardar los valores actuales de `global.ini` y configurar `data_backup_parameter_file` para el tenant de prueba. No activar todavía backups recurrentes de log y catálogo. Usar una credencial local de `hdbuserstore` de alcance adecuado; no pasar la contraseña en el comando, documento ni historial de shell.
4. Desde `SYSTEMDB`, ejecutar `BACKUP DATA FOR <TENANT> USING BACKINT ('<PREFIJO_UNICO>')`. Esperar el resultado y consultar el catálogo del tenant (`M_BACKUP_CATALOG` y `M_BACKUP_CATALOG_FILES`) para identificar estado, backup ID y archivos. Comparar con el listado autenticado antes/después: clave de cada objeto, bytes, hora y correspondencia con el catálogo. Reportar un objeto solo si se pudo comprobar esa correspondencia.

## 4. Criterios de cierre

| Estado | Comprobación |
| --- | --- |
| Configurado | Ruta y JSON visibles desde HANA, programa moderno efectivo. |
| Alcanzable | Listado autenticado desde el entorno con la identidad adjunta. Si el destino no tiene respaldos, decirlo; puede tener otros objetos. |
| Respaldo verificado | Catálogo exitoso y objetos correspondientes con tamaño confirmado. |
| Descargado | Objeto leído con la identidad autorizada y tamaño e integridad corroborados; el listado por sí solo no basta. |
| Restaurado | Recuperación en un tenant de prueba separado con conteos/consultas de control. No restaurar sobre el tenant de origen. |

Si el respaldo falla, guardar el error de HANA y del agente, comprobar si quedaron objetos parciales y restaurar los valores anteriores de `global.ini` si la prueba se abandona. No borrar la evidencia ni cambiar la política de retención. Registrar los resultados reales en la bitácora.

## Fuentes

- [Instalación del agente en Compute Engine](https://docs.cloud.google.cn/sap/docs/agent-for-sap/latest/install-config-on-vm)
- [Configuración oficial de Backint](https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/configure-backint-backup-recovery)
- [Autenticación y acceso a Cloud Storage](https://docs.cloud.google.com/sap/docs/agent-for-sap/latest/backint-backup-recovery)
- [Cambiar la cuenta adjunta a una VM](https://docs.cloud.google.com/compute/docs/instances/change-service-account)
- [Operaciones de SAP HANA, backup y recovery](https://docs.cloud.google.com/sap/docs/sap-hana-operations-guide)

## 5. Resultado verificado (10 de diciembre, 20:15 CST)

Contra los criterios de la sección 4:

| Criterio | Estado | Evidencia |
| --- | --- | --- |
| Configurado | Cumplido | `data_backup_parameter_file` del tenant apunta al JSON de `configurebackint`; confirmado en `m_inifile_contents`. |
| Alcanzable | Cumplido | Escritura y lectura autenticadas del objeto de diagnóstico con la identidad adjunta, HTTP 200 y bytes idénticos. |
| Respaldo verificado | Cumplido | `BACKUP DATA FOR HXE USING BACKINT` en 30.18 s, catálogo `complete data backup` / `successful`, 2 objetos y 2,063,769,600 bytes en el bucket. |
| Descargado | Pendiente | Falta leer los objetos del respaldo con la identidad autorizada y corroborar tamaño e integridad. |
| Restaurado | Pendiente | Falta recuperar en un tenant de prueba separado con conteos de control. |

El detalle completo está en la [bitácora, sección 12](bitacora-gcp.md).
