"""The drives, USB devices and network locations of this computer. No Qt.

Listing them reads no folder, and a network location is never contacted: an absent server
would keep the window waiting."""
# Path from repository root: bureau/drives.py
import os
import sys
from collections import namedtuple
from .i18n import tr

LOCAL, REMOVABLE, NETWORK, OPTICAL = "local", "removable", "network", "optical"
NAMES = {LOCAL: tr("Disque local"), REMOVABLE: tr("Périphérique amovible"), NETWORK: tr("Lecteur réseau"),
         OPTICAL: tr("Lecteur CD/DVD")}
Location = namedtuple("Location", "path name kind")

_TYPES = {2: REMOVABLE, 3: LOCAL, 4: NETWORK, 5: OPTICAL, 6: LOCAL}  # GetDriveTypeW
_NETWORK_SYSTEMS = {"cifs", "smb3", "smbfs", "nfs", "nfs4", "sshfs", "fuse.sshfs", "davfs"}


def _kernel():
    import ctypes
    return ctypes.windll.kernel32


def _mask():
    """One bit for each drive letter in use."""
    return _kernel().GetLogicalDrives()


def _type(root):
    return _TYPES.get(_kernel().GetDriveTypeW(root))


def _volume(root):
    """(label, serial number) of a drive, or None if nothing can be read in it."""
    import ctypes
    kernel, old = _kernel(), ctypes.c_uint(0)
    kernel.SetThreadErrorMode(1, ctypes.byref(old))  # no "insert a disk" box for an empty reader
    try:
        label, serial = ctypes.create_unicode_buffer(261), ctypes.c_uint(0)
        if not kernel.GetVolumeInformationW(root, label, 261, ctypes.byref(serial), None, None, None, 0):
            return None
        return label.value, serial.value
    finally:
        kernel.SetThreadErrorMode(old.value, None)


def _share(letter):
    """The \\\\server\\share a network drive letter stands for, as this computer remembers it."""
    import ctypes
    name, size = ctypes.create_unicode_buffer(1024), ctypes.c_uint(1024)
    return name.value if ctypes.windll.mpr.WNetGetConnectionW(letter, name, ctypes.byref(size)) == 0 else ""


def _mounts():
    """[(mount point, file system)] on Linux."""
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as lines:
            fields = [line.split() for line in lines]
    except OSError:
        return []
    return [(x[1].replace("\\040", " "), x[2]) for x in fields if len(x) > 2]


def locations():
    """[Location] of what is connected now."""
    if sys.platform == "win32":
        found = []
        mask = _mask()
        for number in range(26):
            if not mask & 1 << number:
                continue
            letter = f"{chr(65 + number)}:"
            kind = _type(letter + "\\")
            if not kind:
                continue
            if kind == NETWORK:
                label = _share(letter)
            else:
                volume = _volume(letter + "\\") if kind != OPTICAL else None
                label = volume[0] if volume else ""
            found.append(Location(letter + "\\", f"{label or NAMES[kind]} ({letter})", kind))
        return found
    found = [Location("/", tr("Système (/)"), LOCAL)]
    if sys.platform == "darwin":
        try:
            names = sorted(os.listdir("/Volumes"))
        except OSError:
            names = []
        # the start disk appears there as a link to "/"
        found += [Location(f"/Volumes/{n}", n, REMOVABLE) for n in names if not os.path.islink(f"/Volumes/{n}")]
        return found
    for point, system in _mounts():
        network = system in _NETWORK_SYSTEMS
        if network or point.startswith(("/media/", "/run/media/", "/mnt/")):
            found.append(Location(point, os.path.basename(point) or point, NETWORK if network else REMOVABLE))
    return found


def signature():
    """Changes when a drive is connected or removed. Cheap enough to ask every few seconds."""
    if sys.platform == "win32":
        return _mask()
    return tuple(x.path for x in locations())


def is_network(path):
    """True for a share, or a drive letter standing for one. The share is not contacted."""
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if sys.platform == "win32":
        return drive.startswith("\\\\") or _type(drive + "\\") == NETWORK
    path = os.path.abspath(path)
    return any(system in _NETWORK_SYSTEMS and (path == point or path.startswith(point.rstrip("/") + "/"))
               for point, system in _mounts())


def volume_id(path):
    """The serial number of the disk a path is on, to tell two devices apart that take the same
    drive letter. None on the system disk, on a share, when nothing is there, and off Windows."""
    if sys.platform != "win32":
        return None
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    system = os.environ.get("SystemDrive", "C:")
    if drive.startswith("\\\\") or drive.casefold() == system.casefold() or _type(drive + "\\") == NETWORK:
        return None
    volume = _volume(drive + "\\")
    return volume[1] if volume else None
