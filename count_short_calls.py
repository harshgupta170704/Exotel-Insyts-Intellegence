from db_manager import get_db_connection
import psycopg2
import json

conn = get_db_connection()
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM exotel_call_analytics WHERE data->>'brief_summary' LIKE '%too short%'")
print("Exotel too short:", cur.fetchone()[0])

cur.execute("SELECT COUNT(*) FROM call_analytics WHERE data->>'brief_summary' LIKE '%too short%'")
print("Callerdesk too short:", cur.fetchone()[0])

cur.close()
conn.close()
