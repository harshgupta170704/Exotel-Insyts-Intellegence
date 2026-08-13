import sys
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both")
from data_loader import load_all_analytics

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
df = load_all_analytics(cache_dir)
print(f"Total rows returned by load_all_analytics (no filter): {len(df)}")
if not df.empty:
    print(f"Unique filename count in df: {df['filename'].nunique()}")
