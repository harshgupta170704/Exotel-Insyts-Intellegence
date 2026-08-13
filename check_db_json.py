from db_manager import get_db_connection
import psycopg2
import json
import collections

conn = get_db_connection()
cur = conn.cursor()

def analyze_table(table_name):
    cur.execute(f"SELECT data FROM {table_name};")
    rows = cur.fetchall()
    categories = collections.Counter()
    subcats = collections.Counter()
    
    for r in rows:
        data = r[0]
        if data:
            cat = data.get('category')
            subcat = data.get('subcategory')
            categories[cat] += 1
            subcats[subcat] += 1
            
    print(f"--- {table_name} ---")
    print("Categories:", categories.most_common(5))
    print("Subcategories:", subcats.most_common(5))
    print(f"Total None subcategories: {subcats[None]}")
    print()

analyze_table("call_analytics")
analyze_table("exotel_call_analytics")

cur.close()
conn.close()
