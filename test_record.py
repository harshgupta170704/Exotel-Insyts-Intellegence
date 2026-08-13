import psycopg2
import toml
import json

secrets = toml.load(r'C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml')['postgres']
conn = psycopg2.connect(
    host=secrets['host'],
    port=secrets['port'],
    user=secrets['user'],
    password=secrets['password'],
    dbname=secrets['dbname']
)
cur = conn.cursor()
cur.execute("SELECT data FROM call_analytics WHERE call_id LIKE '%7cf8048d00d0b71e6f3d1ad01eda1a1t%'")
row = cur.fetchone()
if row:
    print(json.dumps(row[0], indent=2))
else:
    print("Not found in call_analytics")
cur.close()
conn.close()
