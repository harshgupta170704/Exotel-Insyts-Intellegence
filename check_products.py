import psycopg2
import toml
import os

secrets_path = os.path.join('C:\\Users\\harsh\\OneDrive\\Desktop\\test-both', 'callerdesk-audio-player', '.streamlit', 'secrets.toml')
secrets = toml.load(secrets_path)
db_config = secrets['postgres']

conn = psycopg2.connect(
    host=db_config['host'],
    port=db_config['port'],
    user=db_config['user'],
    password=db_config['password'],
    dbname=db_config['dbname']
)
cur = conn.cursor()

print('--- CallerDesk Products ---')
cur.execute("SELECT data->>'product_mentioned', COUNT(*) FROM call_analytics GROUP BY data->>'product_mentioned' ORDER BY COUNT(*) DESC LIMIT 10;")
for row in cur.fetchall():
    print(f"{row[0]}: {row[1]}")

print('\n--- Exotel Products ---')
cur.execute("SELECT data->>'product_mentioned', COUNT(*) FROM exotel_call_analytics GROUP BY data->>'product_mentioned' ORDER BY COUNT(*) DESC LIMIT 10;")
for row in cur.fetchall():
    print(f"{row[0]}: {row[1]}")
