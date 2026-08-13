import os
import shutil

src_dirs = [
    r"C:\Users\harsh\Downloads\Insyt-Unified-Cache",
    r"C:\Users\harsh\Downloads\Harsh-exotel",
    r"C:\Users\harsh\Downloads\Harsh-callerdesk"
]
dest_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"

print("Copying missing audio files...")
copied_audio = 0

for src in src_dirs:
    if not os.path.exists(src):
        continue
    for root, dirs, files in os.walk(src):
        rel_path = os.path.relpath(root, src)
        dest_root = os.path.join(dest_dir, rel_path)
        
        if not os.path.exists(dest_root):
            os.makedirs(dest_root, exist_ok=True)
            
        for f in files:
            # ONLY copy .mp3 and .wav files
            if f.endswith(".mp3") or f.endswith(".wav"):
                src_file = os.path.join(root, f)
                dest_file = os.path.join(dest_root, f)
                
                # Copy if it doesn't exist
                if not os.path.exists(dest_file):
                    shutil.copy2(src_file, dest_file)
                    copied_audio += 1

print("Audio copy complete!")
print(f"Total audio files copied: {copied_audio}")
