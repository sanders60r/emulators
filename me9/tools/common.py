"""Shared paths for the ME9 tools. Override the image with the ME9_BIN environment variable."""
import os
BIN = os.environ.get('ME9_BIN', r"D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S17576 - 1X25T07"
      r"\2008 V50 T5 B5254T7 - S17576 P010E500 sw 31286244 AA - accel - read_P1_20261128_185530.bin")
