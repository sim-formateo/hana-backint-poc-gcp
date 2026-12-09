#!/usr/bin/env bash
# Ciclo de restauración real: baja el respaldo desde S3, verifica, y recupera en un tenant separado (HXR). No toca el origen (HXE).
# Uso: demo/restore_cycle.sh <nombre_del_respaldo>   (p. ej. pisa_20261209_220000)
set -uo pipefail
NAME=$1; W=/workspaces/.pisa; E=${EVID:-/tmp/evidence}; mkdir -p $E
HP=$(cat $W/hana.pw); MP=$(cat $W/minio.pw)
HX="sudo docker exec hxe /usr/sap/HXE/HDB90/exe/hdbsql -i 90 -u SYSTEM -p $HP -x -a -C"
S3=":s3,provider=Minio,endpoint='http://localhost:9000',access_key_id=pisaadmin,secret_access_key=$MP:hana-archivo"
now(){ date +%s.%N; }
cnt='SELECT (SELECT COUNT(*) FROM SAPHANADB.ACDOCA) AS ACDOCA,(SELECT COUNT(*) FROM SAPHANADB.MSEG) AS MSEG,(SELECT COUNT(*) FROM SAPHANADB.VBAP) AS VBAP,(SELECT SUM(HSL) FROM SAPHANADB.ACDOCA) AS SUM_HSL,(SELECT SUM(MENGE) FROM SAPHANADB.MSEG) AS SUM_MENGE,(SELECT SUM(NETWR) FROM SAPHANADB.VBAP) AS SUM_NETWR FROM DUMMY'
{
echo "== Origen HXE: conteos y sumas de control =="; $HX -d HXE -A "$cnt"
} > $E/e1_origen.txt 2>&1
{
echo "== Destino SFTP (sftp://localhost:2223) =="; sudo rclone lsl ":sftp,host=localhost,port=2223,user=respaldos,pass=$(rclone obscure $(cat $W/sftp.pw)):hana" 2>&1 | grep "$NAME"
echo; echo "== Destino S3 (RustFS) bucket hana-archivo =="; sudo rclone lsl "$S3/" 2>&1 | grep "$NAME"
echo; echo "== Object Lock: configuración y retención por objeto =="
python3 - <<PY
import boto3
s=boto3.client("s3",endpoint_url="http://localhost:9000",aws_access_key_id="pisaadmin",aws_secret_access_key="$MP",region_name="us-east-1")
print("bucket lock:",s.get_object_lock_configuration(Bucket="hana-archivo")["ObjectLockConfiguration"])
for o in s.list_objects_v2(Bucket="hana-archivo",Prefix="$NAME").get("Contents",[]):
    r=s.get_object_retention(Bucket="hana-archivo",Key=o["Key"])["Retention"]
    print(o["Key"],o["Size"],"retención:",r["Mode"],"hasta",r["RetainUntilDate"])
    try: s.delete_object(Bucket="hana-archivo",Key=o["Key"],VersionId=s.head_object(Bucket="hana-archivo",Key=o["Key"])["VersionId"]); print("  intento de borrado: PERMITIDO (mal)")
    except Exception as e: print("  intento de borrado:", str(e)[:120])
PY
} > $E/e3_destinos.txt 2>&1
{
echo "== SHA-256 del original (volumen de respaldo de HANA) =="; (cd /tmp/data/hxe/backup && sudo sha256sum ${NAME}_*) 
rm -rf /tmp/data/hxe/restore; mkdir -p /tmp/data/hxe/restore; t0=$(now)
echo; echo "== Descarga desde S3 al área de restauración =="; sudo rclone copy "$S3/" /tmp/data/hxe/restore --include "${NAME}*" 2>&1 | grep -v NOTICE
t1=$(now); printf 'tiempo de descarga: %.1f s\n' $(echo "$t1 - $t0" | bc)
echo; echo "== SHA-256 de lo descargado =="; (cd /tmp/data/hxe/restore && sudo sha256sum ${NAME}_*)
echo; echo "== rclone check original vs S3 =="; sudo rclone check /tmp/data/hxe/backup "$S3/" --include "${NAME}*" --one-way 2>&1 | tail -4; echo "rc=${PIPESTATUS[0]}"
echo "== hdbbackupcheck sobre lo descargado =="
sudo chmod 777 /tmp/data/hxe/restore; sudo chmod 644 /tmp/data/hxe/restore/*; for f in /tmp/data/hxe/restore/${NAME}_databackup_*; do sudo docker exec hxe bash -lc "/usr/sap/HXE/HDB90/exe/hdbbackupcheck /hana/mounts/restore/$(basename $f)" 2>&1 | tail -3; echo "rc=$?"; done
} > $E/e4_integridad.txt 2>&1
{
echo "== Crear tenant separado HXR (SYSTEMDB) =="; t0=$(now)
$HX -d SYSTEMDB "DROP DATABASE HXR" 2>&1 | tail -1
$HX -d SYSTEMDB "CREATE DATABASE HXR SYSTEM USER PASSWORD $HP" 2>&1 | tail -2
$HX -d SYSTEMDB "ALTER SYSTEM STOP DATABASE HXR" 2>&1 | tail -2
sleep 5
echo "== RECOVER DATA FOR HXR (sobre los archivos descargados de S3) =="
$HX -d SYSTEMDB "RECOVER DATA FOR HXR USING FILE ('/hana/mounts/restore/$NAME') CLEAR LOG" 2>&1 | tail -3
t1=$(now); printf 'tiempo de creación + restauración: %.1f s\n' $(echo "$t1 - $t0" | bc)
$HX -d SYSTEMDB "SELECT DATABASE_NAME, ACTIVE_STATUS FROM SYS.M_DATABASES" 2>&1
} > $E/e5_restauracion.txt 2>&1
{
echo "== Restaurado HXR =="; $HX -d HXR -A "$cnt"
echo; echo "== Comparación origen vs restaurado =="
a=$($HX -d HXE "$cnt" 2>&1); b=$($HX -d HXR "$cnt" 2>&1)
echo "origen:     $a"; echo "restaurado: $b"; [ "$a" = "$b" ] && echo "RESULTADO: COINCIDEN (conteos y sumas)" || echo "RESULTADO: DIFERENCIAS"
} > $E/e6_comparacion.txt 2>&1
echo listo > $E/done
