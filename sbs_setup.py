#!/usr/bin/env python3
"""Detect and configure the two cameras and display for VideoCombiner."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

from sbs_demo import CONFIG_PATH
from sbs_devices import (FORMATS, FRAME_RATES, VERSION, ProbeError, discover_cameras,
                         discover_display_ports, discover_windows_cameras, probe)


def ordered_modes(modes):
    return [(fmt, rate) for fmt in FORMATS.values() for rate in FRAME_RATES.values()
            if (fmt, rate) in modes]


def mode_label(mode):
    fmt, rate = mode
    fps = next(fps for fps, value in FRAME_RATES.items() if value == rate)
    label = f"1080p {fps:g} fps {fmt.upper()}"
    if fmt == "yuy2" and fps > 30:
        label += " (high USB bandwidth)"
    return label


def camera_label(camera):
    if camera.source != "v4l2src":
        return f"{camera.name} (USB instance {camera.node})"
    device_path = f" via {camera.path}" if camera.path != camera.node else ""
    return f"{camera.name} on USB {camera.usb_port} ({camera.node}){device_path}"


def display_label(port):
    if port is None:
        return "Desktop preview"
    if not port.sbs_refresh_rates:
        return f"{port.name} (connected, no 3840x1080 mode advertised)"
    rates = ", ".join(port.sbs_refresh_rates)
    return f"AR glasses on {port.name} (3840x1080 at {rates} Hz advertised)"


def show_devices(cameras, ports=None):
    print("USB video cameras")
    for camera in cameras:
        print(f"  {camera_label(camera)}")
        modes = ordered_modes(camera.modes)
        print("    " + (", ".join(map(mode_label, modes)) or "No supported 1080p MJPEG or YUY2 modes"))
    if not cameras:
        print("  No USB video capture devices found.")
    if ports is None:
        return
    print("DisplayPort outputs")
    for port in ports:
        print(f"  {display_label(port)}")
    if not ports:
        print("  No connected DisplayPort output found.")


def choose(prompt, choices, label=str, *, default=False):
    print(f"\n{prompt}")
    menu = {str(number): choice for number, choice in enumerate(choices, 1)}
    for number, choice in menu.items():
        print(f"  {number}. {label(choice)}")
    while True:
        selection = input("Choice [1]: " if default else "Choice: ").strip()
        if not selection and default:
            return choices[0]
        if selection in menu:
            return menu[selection]
        print(f"Enter a number from 1 to {len(choices)}.")


def configure(cameras, ports=None):
    def partners(camera):
        return [other for other in cameras
                if other.usb_port != camera.usb_port and camera.modes & other.modes]

    candidates = [camera for camera in cameras if partners(camera)]
    if not candidates:
        raise ProbeError("Connect two USB cameras that share a 1080p30 or 1080p60 MJPEG or YUY2 mode.")

    left = choose("Left camera", candidates, camera_label)
    compatible = partners(left)
    right = choose("Right camera", compatible, camera_label, default=len(compatible) == 1)
    fmt, fps = choose("Capture mode for both cameras", ordered_modes(left.modes & right.modes),
                      mode_label, default=True)

    settings = {"left": str(left.path), "right": str(right.path), "format": fmt, "fps": fps}
    if ports is None:
        settings.update(left_source=left.source, right_source=right.source, sink="preview")
        if fmt == "mjpeg":
            settings["jpeg_decoder"] = "jpegdec"
        return settings

    if fmt == "mjpeg":
        decoders = ["jpegdec (software)"]
        try:
            probe("gst-inspect-1.0", "mppjpegdec")
        except ProbeError:
            pass
        else:
            decoders.insert(0, "mppjpegdec (Rockchip hardware)")
        settings["jpeg_decoder"] = choose("JPEG decoder", decoders, default=True).split()[0]

    display = choose("Output", [port for port in ports if port.sbs_refresh_rates] + [None],
                     display_label, default=True)
    settings["sink"] = "kms" if display else "preview"
    if display:
        settings["connector"] = display.name
    return settings


def save_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    output = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(output.name)
    try:
        with output:
            json.dump(settings, output, indent=2, ensure_ascii=False)
            output.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"VideoCombiner {VERSION}")
    parser.add_argument("--list", action="store_true", help="show detected devices and modes without saving")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH, metavar="FILE", help="settings file to write")
    args = parser.parse_args(argv)
    windows = sys.platform == "win32"
    if not windows and not sys.platform.startswith("linux"):
        parser.error("camera setup is available on Windows and Linux")
    try:
        cameras, warnings = discover_windows_cameras() if windows else discover_cameras()
        ports = None
        if not windows:
            try:
                ports = discover_display_ports()
            except ProbeError as error:
                print(f"DisplayPort detection unavailable: {error}", file=sys.stderr)
                ports = []
        for warning in warnings:
            print(warning, file=sys.stderr)
        show_devices(cameras, ports)
        if args.list:
            return 0
        if ports is not None and not any(port.sbs_refresh_rates for port in ports):
            print("Connect the glasses and enable Full SBS to select direct output.")
        settings = configure(cameras, ports)
        save_settings(args.config, settings)
    except (ProbeError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nSetup canceled.", file=sys.stderr)
        return 130

    print(f"\nSaved settings to {args.config}")
    python = "python" if windows else "python3"
    if args.config == CONFIG_PATH:
        print(f"Start the combiner with {python} sbs_demo.py --config")
    else:
        print(f"Start the combiner with {python} sbs_demo.py --config FILE using the path above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
