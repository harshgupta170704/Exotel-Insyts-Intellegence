from db_manager import get_db_connection
import psycopg2
import pandas as pd

conn = get_db_connection()
cur = conn.cursor()
cur.execute("SELECT data FROM exotel_call_analytics;")
exotel_data = [row[0] for row in cur.fetchall()]
df = pd.DataFrame(exotel_data)
print("Total rows:", len(df))
print("Missing sentiment:", df["sentiment"].isna().sum())
print("Missing category:", df["category"].isna().sum())
print("Missing subcategory:", df["subcategory"].isna().sum())
print("Missing product_mentioned:", df["product_mentioned"].isna().sum())
print("Missing agent_phone:", df["agent_phone"].isna().sum() if "agent_phone" in df.columns else "col missing")
print("Missing customer_phone:", df["customer_phone"].isna().sum() if "customer_phone" in df.columns else "col missing")
