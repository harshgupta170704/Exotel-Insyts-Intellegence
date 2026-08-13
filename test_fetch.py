from db_manager import get_db_connection
import psycopg2
import pandas as pd
import json

def fetch_all():
    conn = get_db_connection()
    cur = conn.cursor()
    
    all_records = []
    
    # Exotel
    cur.execute("SELECT date_str, data FROM exotel_call_analytics;")
    for row in cur.fetchall():
        date_str = row[0].strftime("%Y-%m-%d") if row[0] else None
        data = row[1]
        data['date_str'] = date_str
        all_records.append(data)
        
    # CallerDesk
    cur.execute("SELECT date_str, data FROM call_analytics;")
    for row in cur.fetchall():
        date_str = row[0].strftime("%Y-%m-%d") if row[0] else None
        data = row[1]
        data['date_str'] = date_str
        all_records.append(data)
        
    cur.close()
    conn.close()
    
    df = pd.DataFrame(all_records)
    print(f"Loaded {len(df)} records. Columns: {df.columns}")
    return df

fetch_all()
