from db_manager import get_db_connection
import psycopg2
import json
import os
import glob

conn = get_db_connection()
cur = conn.cursor()

found = 0
not_found = 0

for table, pk_col in [("exotel_call_analytics", "filename"), ("call_analytics", "call_id")]:
    cur.execute(f"SELECT {pk_col} FROM {table} WHERE data->>'brief_summary' LIKE '%too short%'")
    rows = cur.fetchall()
    for row in rows:
        val = row[0].replace(".mp3", "").replace(".wav", "")
        matches = glob.glob(f"C:\\Users\\harsh\\OneDrive\\Desktop\\test-both\\cache\\*\\*{val}*_transcript.txt")
        if matches:
            found += 1
        else:
            not_found += 1

print(f"Found {found} transcripts, missed {not_found}")

cur.close()
conn.close()
