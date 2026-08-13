import psycopg2
import toml
import os

secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
with open(secrets_path, "r") as f:
    secrets = toml.load(f)

db_config = secrets["postgres"]
conn = psycopg2.connect(
    host=db_config["host"],
    port=db_config["port"],
    user=db_config["user"],
    password=db_config["password"],
    dbname=db_config["dbname"]
)

cur = conn.cursor()
cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public';")
tables = cur.fetchall()
print("Tables:", tables)

for t in tables:
    table_name = t[0]
    try:
        cur.execute(f"SELECT COUNT(*) FROM {table_name}")
        print(f"Table {table_name} count:", cur.fetchone()[0])
    except:
        conn.rollback()

cur.close()
conn.close()
