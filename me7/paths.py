"""Where the emulator finds bins, RAM dumps and logging files.

D:\\Foundation\\ECU_File_Archive is the one consolidated archive (ME7, ME9, Denso,
VAG ME7, RAM dumps, logging files, WinOLS), built by ECU_File_Archiver:
    Flash Bins\\<series>\\<software>\\<dataset>\\       Flash Bins\\Stock\\...  (stock reads)
    RAM Dumps\\<software>\\                               Logging Files\\ME7|ME9\\<software>\\
    Declared Stock\\  WinOLS Projects\\  WinOLS Map Packs\\  _Index\\
The logging library the emulator builds XMLs into is D:\\Foundation\\ME7_Logging_Library.

Set ME7_FOUNDATION to override (e.g. another drive). Off Windows the default is
the staged copy used when Claude runs the emulator."""
import os

def _foundation():
    if os.environ.get('ME7_FOUNDATION'):
        return os.environ['ME7_FOUNDATION']
    if os.name == 'nt':
        return r'D:\Foundation'
    return '/mnt/user-data/uploads/Foundation'

FOUNDATION = _foundation().replace('\\', '/').rstrip('/')
ARCHIVE = FOUNDATION + '/ECU_File_Archive'
FLASH = ARCHIVE + '/Flash Bins'
STOCK = FLASH + '/Stock'
RAM_DUMPS = ARCHIVE + '/RAM Dumps'
LOGGING_FILES = ARCHIVE + '/Logging Files'
LIBRARY = FOUNDATION + '/ME7_Logging_Library'
