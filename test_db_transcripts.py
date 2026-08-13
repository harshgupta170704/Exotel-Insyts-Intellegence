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
cur.execute("SELECT filename FROM exotel_call_analytics WHERE filename LIKE '%7cf8048d00d0b71e6f3d1ad01eda1a1t%'")
print(cur.fetchall())
cur.execute("SELECT data->>'transcript' FROM exotel_call_analytics WHERE filename LIKE '%7cf8048d00d0b71e6f3d1ad01eda1a1t%'")
print(cur.fetchall())
cur.close()
conn.close()
