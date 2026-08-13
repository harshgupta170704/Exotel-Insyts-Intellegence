from db_manager import get_db_connection
import psycopg2
import os

conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT DISTINCT date_str FROM exotel_call_analytics;")
db_dates = [row[0].strftime("%Y-%m-%d") for row in cur.fetchall() if row[0]]

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
cache_dates = [d for d in os.listdir(cache_dir) if os.path.isdir(os.path.join(cache_dir, d))]

missing_in_cache = [d for d in db_dates if d not in cache_dates]
print("Dates in DB but not in cache:", missing_in_cache)
print("Number of dates in DB:", len(db_dates))
print("Number of missing:", len(missing_in_cache))

cur.execute("SELECT COUNT(*) FROM exotel_call_analytics WHERE date_str::text = ANY(%s);", (missing_in_cache,))
missing_calls = cur.fetchone()[0]
print("Calls in missing dates:", missing_calls)
