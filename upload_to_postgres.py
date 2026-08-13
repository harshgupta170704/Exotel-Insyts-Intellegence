from db_manager import get_db_connection
import os
import sys
import psycopg2
import json

# Ensure imports work
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both")

from data_loader import load_analytics_for_date

def get_direct_conn():
    return get_db_connection()

def direct_upsert(date_str, analytics_list):
    if not analytics_list:
        return False, "Empty list"
    try:
        conn = get_direct_conn()
        cur = conn.cursor()
        
        query = """
            INSERT INTO exotel_call_analytics (filename, date_str, customer_phone, agent_phone, data, updated_at)
            VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (filename) DO UPDATE 
            SET 
                date_str = EXCLUDED.date_str,
                customer_phone = EXCLUDED.customer_phone,
                agent_phone = EXCLUDED.agent_phone,
                data = EXCLUDED.data,
                updated_at = CURRENT_TIMESTAMP;
        """
        
        for record in analytics_list:
            filename = record.get("filename", "")
            if filename:
                cur.execute(query, (
                    filename, 
                    date_str, 
                    record.get("customer_phone", "Unknown"), 
                    record.get("agent_phone", "Unknown"), 
                    json.dumps(record)
                ))
                
        conn.commit()
        cur.close()
        conn.close()
        return True, None
    except Exception as e:
        return False, str(e)


cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
total_uploaded = 0

print("Scanning cache for AI analytics to upload to Postgres...")
for date_str in sorted(os.listdir(cache_dir)):
    batch_folder = os.path.join(cache_dir, date_str)
    if os.path.isdir(batch_folder) and len(date_str) == 10 and date_str[4] == '-':
        print(f"Processing {date_str}...")
        try:
            records = load_analytics_for_date(batch_folder, date_str)
            if records:
                success, err = direct_upsert(date_str, records)
                if success:
                    print(f"  -> Uploaded {len(records)} records.")
                    total_uploaded += len(records)
                else:
                    print(f"  -> Failed to upload: {err}")
            else:
                print("  -> No valid AI analytics records found.")
        except Exception as e:
            print(f"  -> Encountered error processing date: {e}")

print(f"Upload complete! Successfully synced {total_uploaded} calls into PostgreSQL.")
