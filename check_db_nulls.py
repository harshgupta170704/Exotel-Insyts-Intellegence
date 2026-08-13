from db_manager import get_db_connection
import psycopg2
conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM exotel_call_analytics WHERE data->>'sentiment' IS NULL OR data->>'sentiment' = 'null' OR data->>'sentiment' = '';")
print("Exotel missing sentiment:", cur.fetchone()[0])
cur.execute("SELECT COUNT(*) FROM call_analytics WHERE data->>'sentiment' IS NULL OR data->>'sentiment' = 'null' OR data->>'sentiment' = '';")
print("Callerdesk missing sentiment:", cur.fetchone()[0])
