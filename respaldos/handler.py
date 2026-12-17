"""Respaldo semanal de las bases de Neon a S3 (Lambda `lummo-respaldo`).

Si una base falla se intenta la otra y al final se lanza el error, para que la
ejecución quede marcada como fallida. Restaurar:
    pg_restore --no-owner --no-acl -d <url directa> archivo.dump
"""
import os
import subprocess
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit
import boto3

AQUI = os.path.dirname(os.path.abspath(__file__))


def respaldar(nombre, url, fecha):
    archivo = f"/tmp/lummo_{nombre}.dump"
    # Datos por variables PG*: así la contraseña no aparece en los argumentos del proceso
    u = urlsplit(url)
    entorno = {**os.environ, "LD_LIBRARY_PATH": f"{AQUI}/pg/lib", "PGHOST": u.hostname, "PGPORT": str(u.port or 5432),
               "PGUSER": unquote(u.username), "PGPASSWORD": unquote(u.password), "PGDATABASE": u.path.lstrip("/"),
               "PGSSLMODE": "require", "PGCONNECT_TIMEOUT": "30"}
    r = subprocess.run([f"{AQUI}/pg/bin/pg_dump", "-Fc", "--no-owner", "--no-acl", "-f", archivo],
                       env=entorno, capture_output=True, text=True, timeout=240)
    if r.returncode:
        raise RuntimeError(f"pg_dump terminó con {r.returncode}: {r.stderr[-500:]}")
    lista = subprocess.run([f"{AQUI}/pg/bin/pg_restore", "-l", archivo], env=entorno, capture_output=True, text=True, check=True)
    tablas = lista.stdout.count(" TABLE DATA ")
    if not tablas:
        raise RuntimeError("el respaldo no contiene tablas")
    clave = f"backups/neon/{nombre}/lummo_{nombre}_{fecha}.dump"
    boto3.client("s3").upload_file(archivo, os.environ["BUCKET"], clave, ExtraArgs={"ServerSideEncryption": "AES256"})
    tam = os.path.getsize(archivo)
    os.remove(archivo)
    return {"clave": clave, "tablas": tablas, "bytes": tam}


def handler(event, context):
    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")
    hechos, errores = [], []
    for nombre in ("dev", "prod"):
        try:
            hechos.append(respaldar(nombre, os.environ[f"{nombre.upper()}_URL"], fecha))
        except Exception as e:
            errores.append(f"{nombre}: {e}")
    print({"hechos": hechos, "errores": errores})
    if errores:
        raise RuntimeError("; ".join(errores))
    return hechos
