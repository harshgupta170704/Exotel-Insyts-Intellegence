
import sys
import os
sys.path.append('.')
import db_manager
try:
    conn = db_manager.get_db_connection()
    cur = conn.cursor()
    cur.execute('SELECT COUNT(1) FROM raw_exotel_data WHERE date_created::date = ''2026-01-15'';')
    print('2026-01-15 row count:', cur.fetchone()[0])
except Exception as e:
    print('Error:', e)

