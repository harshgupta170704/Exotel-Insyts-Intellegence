import toml
import psycopg2

with open('callerdesk-audio-player/.streamlit/secrets.toml', 'r') as f:
    secrets = toml.load(f)

db_config = secrets['postgres']
conn = psycopg2.connect(
    host=db_config['host'],
    port=db_config['port'],
    user=db_config['user'],
    password=db_config['password'],
    dbname=db_config['dbname']
)

cur = conn.cursor()
cur.execute("SELECT COUNT(1) FROM raw_exotel_data WHERE date_created::date = '2026-01-15';")
print('2026-01-15 row count:', cur.fetchone()[0])

cur.execute("SELECT COUNT(1) FROM raw_exotel_data WHERE date_created::date = '2026-01-16';")
print('2026-01-16 row count:', cur.fetchone()[0])
