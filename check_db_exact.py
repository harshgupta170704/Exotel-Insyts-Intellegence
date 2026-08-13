from db_manager import get_db_connection
import psycopg2
import json

conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT date_str, data FROM exotel_call_analytics;")
rows1 = cur.fetchall()
cur.execute("SELECT date_str, data FROM call_analytics;")
rows2 = cur.fetchall()
cur.close()
conn.close()

all_dates = set()
for r in rows1:
    if r[0]: all_dates.add(r[0].strftime("%Y-%m-%d"))
for r in rows2:
    if r[0]: all_dates.add(r[0].strftime("%Y-%m-%d"))

print(f"Total rows in exotel_call_analytics: {len(rows1)}")
print(f"Total rows in call_analytics: {len(rows2)}")
print(f"Distinct dates in DB: {len(all_dates)}")

# Let's count how many have valid 'data'
valid_data_exotel = [r for r in rows1 if r[1]]
valid_data_cd = [r for r in rows2 if r[1]]

print(f"Valid data rows exotel: {len(valid_data_exotel)}")
print(f"Valid data rows callerdesk: {len(valid_data_cd)}")

# Check duplicate filenames
filenames = set()
dupes = 0
for r in rows1:
    if r[1] and "filename" in r[1]:
        fname = r[1]["filename"]
        if fname in filenames:
            dupes += 1
        filenames.add(fname)
for r in rows2:
    if r[1] and "filename" in r[1]:
        fname = r[1]["filename"]
        if fname in filenames:
            dupes += 1
        filenames.add(fname)

print(f"Duplicate filenames found: {dupes}")
print(f"Unique filenames across both tables: {len(filenames)}")

