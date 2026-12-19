import sys, os, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ufw_rebuild import rebuild

SRC = r"D:\User\Desktop\l1161\extracted\L1161_firmware\L1161_L1162_IINE-reader.ufw"
TMP = r"D:\User\Desktop\l1161\extracted\_roundtrip_check2.ufw"

rebuild(SRC, TMP, None, verbose=False)
a = open(SRC, "rb").read()
b = open(TMP, "rb").read()
print(f"original  : {len(a)} bytes  sha256={hashlib.sha256(a).hexdigest()[:16]}")
print(f"roundtrip : {len(b)} bytes  sha256={hashlib.sha256(b).hexdigest()[:16]}")
print("IDENTICAL ✅" if a == b else "DIFFERENT ❌")
os.remove(TMP)
