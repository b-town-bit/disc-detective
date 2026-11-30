"""The drives: which there are, and what each says of its disc -- the program's to ask (the user's, 2026-11-29: a
front end asks serve's drives command, nothing of the drive read by it). Optical drives on Windows; mounted discs on
macOS and Linux.
"""
import json
import os
import subprocess
import threading

from . import core as di

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def optical_drives():
    """Optical drives on Windows; mounted discs on macOS / Linux."""
    if os.name == "nt":
        import ctypes
        import string
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        out = []
        for i, letter in enumerate(string.ascii_uppercase):
            root = "%s:\\" % letter
            if mask & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(root) == 5:   # DRIVE_CDROM
                out.append(root)
        return out
    roots = []
    for base in ("/Volumes", "/media", "/run/media", "/mnt"):
        for dirpath, dirs, _x in os.walk(base) if os.path.isdir(base) else []:
            if any(d.upper() in ("VIDEO_TS", "BDMV") for d in dirs):
                roots.append(dirpath)
                dirs[:] = []
            elif dirpath.count(os.sep) - base.count(os.sep) >= 2:
                dirs[:] = []
    return sorted(set(roots))


def drive_identity(drive):
    """An optical drive's make and model, asked of the drive itself ("PIONEER BD-RW BDR-XD07U"):
    the storage device query, which needs no disc and doesn't read one, so Windows' device
    inventory (WMI) needn't answer: it can stall after a drive has (Win32_CDROMDrive waiting
    minutes). None if the drive doesn't say. Windows only."""
    import ctypes
    import ctypes.wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = w.HANDLE
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD,
                                  ctypes.POINTER(w.DWORD), w.LPVOID]
    k.CloseHandle.argtypes = [w.HANDLE]
    # (no access asked: the device's own description only; shared, opened as it is)
    h = k.CreateFileW(r"\\.\%s" % drive.rstrip("\\/"), 0, 3, None, 3, 0, None)
    if h is None or h == w.HANDLE(-1).value:
        return None
    try:
        query = (ctypes.c_ulong * 3)(0, 0, 0)        # StorageDeviceProperty, PropertyStandardQuery
        buf = ctypes.create_string_buffer(1024)
        got = w.DWORD()
        if not k.DeviceIoControl(h, 0x2D1400, query, ctypes.sizeof(query), buf, 1024, ctypes.byref(got), None):
            return None                              # (IOCTL_STORAGE_QUERY_PROPERTY)
        raw = buf.raw

        def text(at):                                # (a STORAGE_DEVICE_DESCRIPTOR's strings, by offset)
            off = int.from_bytes(raw[at:at + 4], "little")
            return raw[off:raw.index(b"\0", off)].decode("ascii", "replace").strip() if 0 < off < len(raw) else ""
        vendor, product = text(12), text(16)
        if vendor.upper() in ("ATA", "SATA", "SCSI", "USB"):    # (the connection, not the make)
            vendor = ""
        return " ".join((vendor + " " + product).split()) or None
    finally:
        k.CloseHandle(h)


DRIVE_ASK_WAIT = 3.0     # seconds a drive has to say what it is


def drive_models(drives=None):
    """{"D:": "HL-DT-ST BD-RE WH16NS40", ...}: each optical drive's make and model. Windows: asked
    of each drive (drive_identity, DRIVE_ASK_WAIT each), Windows' device inventory only for any
    that didn't say."""
    out = {}
    if os.name == "nt":
        for d in optical_drives() if drives is None else drives:
            box = {}
            t = threading.Thread(target=lambda d=d: box.update(name=drive_identity(d)), daemon=True)
            t.start()
            t.join(DRIVE_ASK_WAIT)
            if box.get("name"):
                out[d.rstrip("\\/").upper()] = box["name"]
        if out and len(out) == len(optical_drives() if drives is None else drives):
            return out
    try:
        if os.name == "nt":
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_CDROMDrive | Select-Object Drive, Caption | ConvertTo-Json"],
                               capture_output=True, text=True, errors="replace", timeout=20, creationflags=NO_WINDOW)
            rows = json.loads(r.stdout or "[]")
            for row in rows if isinstance(rows, list) else [rows]:
                if row.get("Drive") and row.get("Caption"):
                    out.setdefault(row["Drive"].rstrip("\\/").upper(), " ".join(row["Caption"].split()))
        else:
            for dev in sorted(os.listdir("/sys/block")) if os.path.isdir("/sys/block") else []:
                if dev.startswith("sr"):
                    bits = []
                    for f in ("vendor", "model"):
                        try:
                            with open("/sys/block/%s/device/%s" % (dev, f)) as fh:
                                bits.append(fh.read().strip())
                        except OSError:
                            pass
                    if bits:
                        out["/DEV/" + dev.upper()] = " ".join(bits)
    except Exception:
        pass
    return out


DRIVE_WAIT = 3.0          # seconds a drive has to answer before it's "busy" (not ready)
_probes = {}              # {drive: its last question's thread}: one stuck isn't asked another


def probe(d, wait=DRIVE_WAIT):
    """One drive's answer, waited on `wait` at most: {"drive", "state": ready | empty | busy, "label"}. A drive still
    stuck on the last question (a USB drive after a read: Windows lists it, but any question waits on it) isn't asked
    another: that one's waited on again."""
    t = _probes.get(d)
    if t is None or not t.is_alive():
        box = {}

        def ask():
            box["has"] = os.path.isdir(d)
            box["label"] = di.volume_label(d) if box["has"] else None
        t = threading.Thread(target=ask, daemon=True, name="drive-probe")
        t.box = box
        _probes[d] = t
        t.start()
    t.join(wait)
    if t.is_alive():
        return {"drive": d, "state": "busy", "label": None}
    if not t.box.get("has"):
        return {"drive": d, "state": "empty", "label": None}
    return {"drive": d, "state": "ready", "label": t.box.get("label")}
