"""Discover USB camera modes on Windows and Linux, and Rockchip displays."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import os
from pathlib import Path
import re
import shutil
import subprocess


EYE_WIDTH = 1920
HEIGHT = 1080
VERSION = "0.2.1"
FORMATS = {"MJPG": "mjpeg", "YUYV": "yuy2"}
FRAME_RATES = {60.0: "60", 59.94: "60000/1001", 30.0: "30", 29.97: "30000/1001"}
WINDOWS_SOURCES = ("mfvideosrc", "ksvideosrc")


class ProbeError(RuntimeError):
    """A hardware query could not be completed."""


@dataclass(frozen=True)
class Camera:
    name: str
    node: str
    path: str
    usb_port: str
    modes: frozenset[tuple[str, str]]
    source: str = "v4l2src"


@dataclass(frozen=True)
class DisplayPort:
    name: str
    connector_id: int
    sbs_refresh_rates: tuple[str, ...]


def probe(*command, timeout=5):
    executable = shutil.which(command[0])
    if not executable:
        raise ProbeError(f"{command[0]} is missing. See the setup packages in README.md.")
    try:
        result = subprocess.run(
            [executable, *command[1:]], capture_output=True, text=True, errors="replace", check=True,
            timeout=timeout, env={**os.environ, "LC_ALL": "C"},
        )
    except FileNotFoundError as error:
        raise ProbeError(f"{command[0]} is missing. See the setup packages in README.md.") from error
    except subprocess.TimeoutExpired as error:
        raise ProbeError(f"{' '.join(command)} timed out.") from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout).strip()
        raise ProbeError(detail or f"{' '.join(command)} exited with status {error.returncode}.") from error
    return result.stdout


def parse_camera_modes(output):
    modes = set()
    current_format = None
    full_hd = False
    for line in output.splitlines():
        line = line.strip()
        pixel_format = re.match(r"^\[\d+\]:\s+'([^']+)'", line)
        if pixel_format:
            current_format = FORMATS.get(pixel_format[1])
            full_hd = False
        elif line.startswith("Size:"):
            full_hd = line.split() == ["Size:", "Discrete", f"{EYE_WIDTH}x{HEIGHT}"]
        elif current_format and full_hd:
            interval = re.match(r"^Interval:\s+Discrete\b.*\((\d+(?:\.\d+)?) fps\)", line)
            if interval and (rate := FRAME_RATES.get(float(interval[1]))):
                modes.add((current_format, rate))
    return frozenset(modes)


def discover_cameras(dev_root=Path("/dev"), sys_root=Path("/sys/class/video4linux")):
    if not shutil.which("v4l2-ctl"):
        raise ProbeError("v4l2-ctl is missing. Install v4l-utils on the Orange Pi.")

    aliases = {}
    for directory in ("by-path", "by-id"):
        for link in sorted((dev_root / "v4l" / directory).glob("*")):
            if link.is_symlink():
                aliases.setdefault(link.resolve(), link)

    cameras = []
    warnings = []
    for node in sorted(dev_root.glob("video[0-9]*")):
        if not re.fullmatch(r"video\d+", node.name):
            continue
        entry = sys_root / node.name
        usb_device = next((parent for parent in entry.resolve().parents
                           if (parent / "idVendor").is_file()), None)
        if usb_device is None:
            continue
        try:
            output = probe("v4l2-ctl", "--device", str(node), "--list-formats-ext")
        except ProbeError as error:
            warnings.append(f"{node}: {error}")
            continue
        if not re.search(r"^\s*\[\d+\]:\s+'", output, re.MULTILINE):
            continue  # UVC metadata nodes do not enumerate video formats.
        try:
            name = (entry / "name").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            name = node.name
        path = aliases.get(node.resolve(), node)
        cameras.append(Camera(name or node.name, str(node), str(path), usb_device.name, parse_camera_modes(output)))
    return cameras, warnings


def parse_windows_modes(device_lines):
    modes = set()
    for line in device_lines:
        caps = re.sub(r"^\s*caps\s*:\s*", "", line).strip()
        if caps.startswith("image/jpeg,"):
            fmt = "mjpeg"
        elif caps.startswith("video/x-raw,") and re.search(r"\bYUY2\b", caps):
            fmt = "yuy2"
        else:
            continue
        if not (re.search(rf"\bwidth=(?:\(int\))?{EYE_WIDTH}\b", caps)
                and re.search(rf"\bheight=(?:\(int\))?{HEIGHT}\b", caps)):
            continue

        interval = re.search(r"\bframerate=(?:\(fraction\))?\s*(\[[^\]]+\]|\{[^}]+\}|\d+/\d+)", caps)
        if not interval:
            continue
        value = interval[1]
        rates = [Fraction(int(n), int(d)) for n, d in re.findall(r"(\d+)/(\d+)", value) if int(d)]
        for rate_text in FRAME_RATES.values():
            rate = Fraction(rate_text)
            if value.startswith("[") and len(rates) == 2:
                # For a range use the nominal rates. Offer NTSC rates when explicitly listed.
                supported = rate.denominator == 1 and rates[0] <= rate <= rates[1]
            else:
                supported = rate in rates
            if supported:
                modes.add((fmt, rate_text))
    return frozenset(modes)


def parse_windows_cameras(output):
    cameras_by_port = {}
    for device in output.split("Device found:")[1:]:
        name = re.search(r"^\s*name\s*:\s*([^\r\n]+)", device, re.MULTILINE)
        source = re.search(r"^\s*gst-launch-1\.0\s+(mfvideosrc|ksvideosrc)\b", device, re.MULTILINE)
        if not name or not source:
            continue
        path_property = re.search(r"^\s*device\.path\s*=\s*([^\r\n]+)", device, re.MULTILINE)
        if path_property:
            path = path_property[1].strip()
        else:
            # Kernel Streaming does not report a device.path property. Its example quotes the path.
            launch_path = re.search(r"\bdevice-path=(['\"])([^\r\n]*?)\1\s", device[source.end():])
            if not launch_path:
                continue
            path = re.sub(r"\\(.)", r"\1", launch_path[2])
        usb = re.search(r"usb#([^#]+)#([^#]+)#", path, re.IGNORECASE)
        if not usb:
            continue
        port = f"{usb[1]}#{usb[2]}".casefold()
        modes = parse_windows_modes(device.splitlines())
        camera = Camera(name[1].strip(), usb[2], path, port, modes, source[1])
        existing = cameras_by_port.get(port)
        if not existing or (bool(camera.modes), camera.source == "mfvideosrc") > (
            bool(existing.modes), existing.source == "mfvideosrc"
        ):
            cameras_by_port[port] = camera
    return list(cameras_by_port.values())


def discover_windows_cameras():
    return parse_windows_cameras(probe("gst-device-monitor-1.0", "Video/Source", timeout=20)), []


def parse_display_ports(output):
    ports = {}
    current = None
    for line in output.splitlines():
        line = line.strip()
        connector = re.match(r"^(\d+)\s+\d+\s+(connected|disconnected|unknown)\s+(\S+)", line)
        if connector:
            connector_id, status, name = connector.groups()
            current = name if status == "connected" and name.startswith("DP-") else None
            if current:
                ports[current] = (int(connector_id), [])
        elif current:
            mode = re.match(rf"^(?:#\d+\s+)?{2 * EYE_WIDTH}x{HEIGHT}\s+(\d+(?:\.\d+)?)\s", line)
            if mode:
                ports[current][1].append(mode[1])
    return [DisplayPort(name, connector_id, tuple(dict.fromkeys(rates)))
            for name, (connector_id, rates) in ports.items()]


def discover_display_ports():
    return parse_display_ports(probe("modetest", "-M", "rockchip", "-c"))
