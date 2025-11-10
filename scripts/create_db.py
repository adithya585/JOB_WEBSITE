import os
import sys
import psycopg2

HOST = os.getenv("PGHOST", "localhost")
PORT = int(os.getenv("PGPORT", "5432"))
USER = os.getenv("PGUSER", "postgres")
PASSWORD = os.getenv("PGPASSWORD", "postgres")
TARGET_DB = os.getenv("PGDATABASE", "jobboard")

try:
    conn = psycopg2.connect(dbname="postgres", user=USER, password=PASSWORD, host=HOST, port=PORT)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TARGET_DB,))
    row = cur.fetchone()
    if row is None:
        cur.execute(f"CREATE DATABASE {TARGET_DB}")
        print("created")
    else:
        print("exists")
except Exception as e:
    print("error:", e)
    sys.exit(1)
finally:
    try:
        cur.close()
        conn.close()
    except Exception:
        pass
