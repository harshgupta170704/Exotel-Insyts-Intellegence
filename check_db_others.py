from db_manager import get_db_connection
import psycopg2
import json

conn = get_db_connection()
cur = conn.cursor()

cur.execute("SELECT data FROM exotel_call_analytics;")
rows = cur.fetchall()

print("--- exotel_call_analytics: Others ---")
count = 0
for r in rows:
    data = r[0]
    if data and data.get("category") == "Others":
        print("-", data.get("brief_summary"))
        count += 1
        if count >= 10:
            break

cur.execute("SELECT data FROM call_analytics;")
rows = cur.fetchall()

print("\n--- call_analytics: Others ---")
count = 0
for r in rows:
    data = r[0]
    if data and data.get("category") == "Others":
        print("-", data.get("brief_summary"))
        count += 1
        if count >= 10:
            break

cur.close()
conn.close()
