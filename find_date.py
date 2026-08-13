import os

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"
for d in os.listdir(cache_dir):
    d_path = os.path.join(cache_dir, d)
    if os.path.isdir(d_path):
        audio = len([f for f in os.listdir(d_path) if f.endswith(".wav") or f.endswith(".mp3")])
        if audio == 279:
            print(f"Date {d} has exactly 279 calls")
