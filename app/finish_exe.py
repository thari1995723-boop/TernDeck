"""Finish TernDeck.exe when PyInstaller stops at its very last step.

On some Windows PCs (virus scanner or a locked file) PyInstaller cannot rewrite the finished exe to set
the build time and the PE checksum. This script does the same two things on a fresh copy and then
replaces the exe. Usage: python finish_exe.py dist\\TernDeck.exe
"""
import os
import struct
import sys
import time

import pefile


def finish(path: str) -> None:
    with open(path, "rb") as f:
        raw = f.read()
    pe = pefile.PE(data=raw)
    stamp = int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))
    pe.FILE_HEADER.TimeDateStamp = stamp
    for entry in getattr(pe, "DIRECTORY_ENTRY_DEBUG", []):
        if entry.struct.TimeDateStamp:
            entry.struct.TimeDateStamp = stamp
    data = pe.write()
    pe.close()
    check = pefile.PE(data=data)
    offset = check.OPTIONAL_HEADER.get_field_absolute_offset("CheckSum")
    value = check.generate_checksum()
    check.close()
    data = data[:offset] + struct.pack("<I", value) + data[offset + 4:]
    temp = path + ".fixed"
    with open(temp, "wb") as f:
        f.write(data)
    last = None
    for _ in range(20):                      # the scanner may hold the old file for a moment
        try:
            os.replace(temp, path)
            return
        except OSError as e:
            last = e
            time.sleep(0.5)
    raise last


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit("Usage: python finish_exe.py path\\to\\TernDeck.exe")
    finish(sys.argv[1])
    print("Finished", sys.argv[1])
