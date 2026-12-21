"""Windows' side of layers.py: the drive's disc structure (READ DISC STRUCTURE through SCSI pass-through) and where a
file's pieces sit on the disc (FSCTL_GET_RETRIEVAL_POINTERS). Both read-only, neither needs an administrator
(checked on Windows 11 with the Pioneer BDR-XD07U). Failures raise OSError."""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys

_k32 = None
if sys.platform == "win32":     # (importable anywhere, for the build's self-check: used only on Windows)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.restype = wt.HANDLE
    _k32.CreateFileW.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE)
    _k32.DeviceIoControl.argtypes = (wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD,
                                     ctypes.POINTER(wt.DWORD), ctypes.c_void_p)
    _k32.CloseHandle.argtypes = (wt.HANDLE,)
    _k32.GetDriveTypeW.argtypes = (wt.LPCWSTR,)
INVALID = wt.HANDLE(-1).value

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000    # (pass-through wants both on the drive's handle)
FILE_READ_ATTRIBUTES = 0x80
SHARE_ALL = 7
OPEN_EXISTING = 3
IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
FSCTL_GET_RETRIEVAL_POINTERS = 0x90073
ERROR_MORE_DATA = 234
READ_DISC_STRUCTURE = 0xAD
SCSI_IOCTL_DATA_IN = 1
PASS_THROUGH_TIMEOUT = 10               # seconds the drive has to answer
# SCSI_PASS_THROUGH_DIRECT, 64-bit (56 bytes): Length, ScsiStatus, PathId, TargetId, Lun, CdbLength,
# SenseInfoLength, DataIn, (pad), DataTransferLength, TimeOutValue, (pad), DataBuffer, SenseInfoOffset, Cdb[16],
# (pad); its sense bytes after it
SPTD = struct.Struct("<HBBBBBBBxxxIIxxxxQI16sxxxx")
SPTD_POINTER = 8                        # (its DataBuffer's size: the layout above is 64-bit Windows')
SENSE_BYTES = 32
DRIVE_CDROM = 5                         # GetDriveType's word for an optical drive
RUNS_BUFFER = 64 * 1024                 # bytes for a file's pieces (16 each: a disc file has a handful)


def _open(path, access):
    h = _k32.CreateFileW(path, access, SHARE_ALL, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID):
        raise ctypes.WinError(ctypes.get_last_error())
    return h


def disc_drive(path):
    """Whether path is an optical drive's root ("E:/"), not a folder (a disc copied to one) or another kind of drive."""
    letter, rest = os.path.splitdrive(path)
    return bool(letter) and rest.strip("/\\") == "" and _k32.GetDriveTypeW(letter + "\\") == DRIVE_CDROM


def disc_structure(drive, media, size):
    """The drive's answer to READ DISC STRUCTURE, format 0, for media (0 DVD, 1 Blu-ray): up to size bytes, its
    4-byte header first. drive: the disc's root ("E:/" or "E:")."""
    if ctypes.sizeof(ctypes.c_void_p) != SPTD_POINTER:
        raise OSError("SCSI pass-through laid out for 64-bit Windows only")
    letter = os.path.splitdrive(drive)[0] or drive[:2]
    h = _open(r"\\.\%s" % letter, GENERIC_READ | GENERIC_WRITE)
    try:
        data = ctypes.create_string_buffer(size)
        cdb = bytes([READ_DISC_STRUCTURE, media, 0, 0, 0, 0, 0, 0, size >> 8, size & 0xFF, 0, 0])
        whole = ctypes.create_string_buffer(SPTD.pack(SPTD.size, 0, 0, 0, 0, len(cdb), SENSE_BYTES, SCSI_IOCTL_DATA_IN,
                                                      size, PASS_THROUGH_TIMEOUT, ctypes.addressof(data), SPTD.size,
                                                      cdb) + bytes(SENSE_BYTES))
        got = wt.DWORD()
        if not _k32.DeviceIoControl(h, IOCTL_SCSI_PASS_THROUGH_DIRECT, whole, len(whole), whole, len(whole),
                                    ctypes.byref(got), None):
            raise ctypes.WinError(ctypes.get_last_error())
        status = whole.raw[2]           # (ScsiStatus: 0 is good)
        if status:
            raise OSError("the drive refused READ DISC STRUCTURE (SCSI status %d)" % status)
        return data.raw
    finally:
        _k32.CloseHandle(h)


def file_runs(path):
    """Where a file's pieces sit on its disc, in the file's order: [(first sector, sectors)]."""
    h = _open(path, FILE_READ_ATTRIBUTES)
    try:
        start = ctypes.c_longlong(0)
        out = ctypes.create_string_buffer(RUNS_BUFFER)
        got = wt.DWORD()
        if not _k32.DeviceIoControl(h, FSCTL_GET_RETRIEVAL_POINTERS, ctypes.byref(start), 8, out, RUNS_BUFFER,
                                    ctypes.byref(got), None):
            err = ctypes.get_last_error()
            if err != ERROR_MORE_DATA:
                raise ctypes.WinError(err)
        count, first_vcn = struct.unpack_from("<I4xq", out.raw)
        runs, vcn = [], first_vcn
        for i in range(count):
            next_vcn, lcn = struct.unpack_from("<qq", out.raw, 16 + 16 * i)
            runs.append((lcn, next_vcn - vcn))
            vcn = next_vcn
        return runs
    finally:
        _k32.CloseHandle(h)
