from db_manager import get_db_connection
import psycopg2
import json

conn = get_db_connection()
cur = conn.cursor()

cur.execute("SELECT data->>'brief_summary', data FROM exotel_call_analytics WHERE data->>'brief_summary' LIKE '%too short%' LIMIT 10")
rows = cur.fetchall()
for summary, data_str in rows:
    data = json.loads(data_str) if isinstance(data_str, str) else data_str
    print("---")
    print("Summary:", summary)
    print("Transcript:", data.get('transcript', 'NO TRANSCRIPT FIELD'))

cur.execute("SELECT data->>'brief_summary', data FROM call_analytics WHERE data->>'brief_summary' LIKE '%too short%' LIMIT 10")
rows = cur.fetchall()
for summary, data_str in rows:
    data = json.loads(data_str) if isinstance(data_str, str) else data_str
    print("---")
    print("Summary:", summary)
    print("Transcript:", data.get('transcript', 'NO TRANSCRIPT FIELD'))

cur.close()
conn.close()
