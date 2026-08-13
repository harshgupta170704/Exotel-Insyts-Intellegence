from db_manager import get_db_connection
import psycopg2
conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT COUNT(DISTINCT date_str) FROM exotel_call_analytics;")
print(f"Distinct dates in exotel DB: {cur.fetchone()[0]}")
cur.execute("SELECT COUNT(DISTINCT date_str) FROM call_analytics;")
print(f"Distinct dates in callerdesk DB: {cur.fetchone()[0]}")

cur.execute("SELECT date_str, COUNT(*) FROM exotel_call_analytics GROUP BY date_str ORDER BY date_str;")
print("Exotel dates:", cur.fetchall()[:5])
