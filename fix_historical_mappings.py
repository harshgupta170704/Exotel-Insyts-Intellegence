import os
import json
import glob
import sys
import psycopg2
import toml

sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both")
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")

from db_manager import get_db_connection
from semantic_mapper import semantically_map_product
import call_analyzer

def fix_postgres():
    print("Fixing Postgres data in 'exotel_call_analytics'...")
    try:
        secrets_path = r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml"
        with open(secrets_path, "r") as f:
            secrets = toml.load(f)
        
        db_config = secrets["postgres"]
        conn = psycopg2.connect(
            host=db_config["host"],
            port=db_config["port"],
            user=db_config["user"],
            password=db_config["password"],
            dbname=db_config["dbname"]
        )
        cur = conn.cursor()
        
        cur.execute("SELECT filename, data FROM exotel_call_analytics")
        records = cur.fetchall()
        
        updates = 0
        for filename, data in records:
            if not isinstance(data, dict):
                continue
                
            raw_cat = data.get("category", "")
            raw_subcat = data.get("subcategory", "")
            new_cat, new_subcat = call_analyzer.map_to_exotel(raw_cat, raw_subcat)
            
            new_product = semantically_map_product(data.get("product_mentioned", ""))
            
            if data.get("category") != new_cat or data.get("subcategory") != new_subcat or data.get("product_mentioned") != new_product:
                data["category"] = new_cat
                data["subcategory"] = new_subcat
                data["product_mentioned"] = new_product
                
                cur.execute(
                    "UPDATE exotel_call_analytics SET data = %s WHERE filename = %s",
                    (json.dumps(data), filename)
                )
                updates += 1
                
        conn.commit()
        cur.close()
        conn.close()
        print(f"Fixed {updates} records in Postgres.")
    except Exception as e:
        print(f"Postgres update failed: {e}")

def fix_local_json():
    print("\nFixing local JSON cache files...")
    cache_dirs = [
        r"C:\Users\harsh\Downloads\Insyt-Unified-Cache",
        r"C:\Users\harsh\OneDrive\Desktop\test-both\cache",
        r"C:\Users\harsh\OneDrive\Desktop\test-both\downloaded_data"
    ]
    
    total_files_fixed = 0
    total_records_fixed = 0
    
    for base_dir in cache_dirs:
        if not os.path.exists(base_dir):
            continue
            
        for root, _, files in os.walk(base_dir):
            if "call_analytics.json" in files:
                filepath = os.path.join(root, "call_analytics.json")
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        records = json.load(f)
                    
                    if not isinstance(records, list):
                        continue
                        
                    file_needs_update = False
                    for data in records:
                        raw_cat = data.get("category", "")
                        raw_subcat = data.get("subcategory", "")
                        new_cat, new_subcat = call_analyzer.map_to_exotel(raw_cat, raw_subcat)
                        new_product = semantically_map_product(data.get("product_mentioned", ""))
                        
                        if data.get("category") != new_cat or data.get("subcategory") != new_subcat or data.get("product_mentioned") != new_product:
                            data["category"] = new_cat
                            data["subcategory"] = new_subcat
                            data["product_mentioned"] = new_product
                            file_needs_update = True
                            total_records_fixed += 1
                            
                    if file_needs_update:
                        with open(filepath, 'w', encoding='utf-8') as f:
                            json.dump(records, f, indent=2)
                        total_files_fixed += 1
                        
                except Exception as e:
                    print(f"Failed to process {filepath}: {e}")
                    
    print(f"Fixed {total_records_fixed} records across {total_files_fixed} JSON files.")

if __name__ == "__main__":
    fix_postgres()
    fix_local_json()
    print("\nAll historical data fixed successfully!")
