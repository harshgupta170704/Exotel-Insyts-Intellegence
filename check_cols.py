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
cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='exotel_call_analytics';")
print(cur.fetchall())
