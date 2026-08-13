from db_manager import get_db_connection
import psycopg2
import json
import os
import glob

conn = get_db_connection()
cur = conn.cursor()

cur.execute("SELECT filename, data FROM exotel_call_analytics WHERE data->>'brief_summary' LIKE '%too short%' LIMIT 5")
rows = cur.fetchall()
for filename, data_str in rows:
    call_id = filename.replace(".mp3", "")
    print("---", call_id)
    # find transcript in cache
    matches = glob.glob(f"C:\\Users\\harsh\\OneDrive\\Desktop\\test-both\\cache\\*\\{call_id}_transcript.txt")
    if matches:
        with open(matches[0], "r", encoding="utf-8") as f:
            print(f.read().strip())
    else:
        print("Transcript not found locally")

cur.close()
conn.close()
