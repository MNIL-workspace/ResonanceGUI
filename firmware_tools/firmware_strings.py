"""Decode an Intel HEX dump and list printable strings (read-only helper)."""
import re, sys
data = bytearray(32768)
top = 0
for line in open(sys.argv[1]):
    line = line.strip()
    if not line.startswith(":"): continue
    b = bytes.fromhex(line[1:])
    n, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
    if typ == 0:
        data[addr:addr + n] = b[4:4 + n]
        top = max(top, addr + n)
used = len(bytes(data[:top]).rstrip(b"\xff"))
print(f"flash used ~{used} bytes")
keys = [b"Ready", b"main2.ch", b"_sol.txt", b"loading.load_bar", b"page main", b"VLV1"]
for k in keys:
    print(f"{k.decode():20s}", "FOUND" if k in data else "-")
print("---- strings (len>=4) ----")
for m in re.finditer(rb"[\x20-\x7e]{4,}", bytes(data[:top])):
    print(m.group().decode())
