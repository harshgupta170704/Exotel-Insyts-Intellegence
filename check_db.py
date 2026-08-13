from db_manager import get_db_connection
import psycopg2
conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM exotel_call_analytics;")
exotel_count = cur.fetchone()[0]
cur.execute("SELECT COUNT(*) FROM call_analytics;")
callerdesk_count = cur.fetchone()[0]
print(f"exotel_call_analytics: {exotel_count}")
print(f"call_analytics: {callerdesk_count}")
print(f"Total: {exotel_count + callerdesk_count}")
