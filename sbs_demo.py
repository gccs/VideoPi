#!/usr/bin/env python3
"""Launch a local GStreamer demo for two 1080p inputs and one SBS output."""

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from sbs_devices import EYE_WIDTH, HEIGHT, VERSION, WINDOWS_SOURCES, ProbeError, discover_display_ports


MIX_FORMAT = "NV12"
if sys.platform == "win32":
    CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "VideoCombiner" / "sbs.json"
else:
    CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "videocombiner" / "sbs.json"
CONFIG_KEYS = {"left", "right", "left_source", "right_source", "fps", "format", "jpeg_decoder",
               "sink", "connector", "connector_id"}


def positive_int(value):
    number = int(value)
    if not 1 <= number <= 2**31 - 1:
        raise argparse.ArgumentTypeError("expected a positive 32-bit integer")
    return number


def frame_rate(value):
    try:
        rate = Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise argparse.ArgumentTypeError("use a frame rate such as 60 or 60000/1001") from error
    if not 1 <= rate.numerator <= 2**31 - 1 or rate.denominator > 2**31 - 1:
        raise argparse.ArgumentTypeError("frame rate must be a positive 32-bit fraction")
    return f"{rate.numerator}/{rate.denominator}"


def config_args(path):
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("expected a JSON object")
    options = []
    for key, value in settings.items():
        if key not in CONFIG_KEYS:
            raise ValueError(f"unknown setting {key!r}")
        if not isinstance(value, str) and (key not in {"fps", "connector_id"} or type(value) is not int):
            raise ValueError(f"invalid value for {key!r}")
        if not str(value).strip():
            raise ValueError(f"empty value for {key!r}")
        options.append(f"--{key.replace('_', '-')}={value}")
    return options


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, argument_default=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"VideoCombiner {VERSION}")
    parser.add_argument("--config", nargs="?", const=CONFIG_PATH, type=Path,
                        metavar="FILE", help="load settings saved by sbs_setup.py")
    parser.add_argument("--left", metavar="DEVICE", help="left camera device path")
    parser.add_argument("--right", metavar="DEVICE", help="right camera device path")
    parser.add_argument("--left-source", choices=("v4l2src", *WINDOWS_SOURCES), help="left GStreamer camera source")
    parser.add_argument("--right-source", choices=("v4l2src", *WINDOWS_SOURCES), help="right GStreamer camera source")
    parser.add_argument("--fps", type=frame_rate, help="pipeline frame rate (default 60)")
    parser.add_argument("--format", choices=("mjpeg", "yuy2"), help="camera format (default mjpeg)")
    parser.add_argument("--jpeg-decoder", choices=("jpegdec", "mppjpegdec"), help="JPEG decoder (default jpegdec)")
    parser.add_argument("--sink", choices=("preview", "kms", "fake"), help="video output (default preview)")
    connector = parser.add_mutually_exclusive_group()
    connector.add_argument("--connector", metavar="NAME", help="connected DisplayPort name, such as DP-1")
    connector.add_argument("--connector-id", type=positive_int, help="Rockchip DRM connector ID for KMS")
    parser.add_argument("--frames", type=positive_int, help="stop after this many source buffers per eye")
    parser.add_argument("--verbose", action="store_true", help="show negotiated GStreamer caps")
    cli = vars(parser.parse_args(argv))

    saved = {}
    if "config" in cli:
        try:
            options = config_args(cli["config"])
        except (OSError, ValueError) as error:
            parser.error(f"could not load {cli['config']}: {error}. Run sbs_setup.py to save settings.")
        saved = vars(parser.parse_args(options))
        if cli.get("sink", "kms") != "kms" or "connector_id" in cli:
            saved.pop("connector", None)
        if cli.get("sink", "kms") != "kms" or "connector" in cli:
            saved.pop("connector_id", None)
    windows = sys.platform == "win32"
    default_source = "mfvideosrc" if windows else "v4l2src"
    defaults = {
        "left": None, "right": None, "fps": "60/1", "format": "mjpeg", "jpeg_decoder": "jpegdec",
        "sink": "preview", "connector": None, "connector_id": None, "frames": None, "verbose": False,
        "left_source": default_source, "right_source": default_source,
    }
    args = argparse.Namespace(**{**defaults, **saved, **cli})

    if bool(args.left) != bool(args.right):
        parser.error("provide both --left and --right, or omit them for test patterns")
    if args.left:
        sources = WINDOWS_SOURCES if windows else ("v4l2src",)
        if not {args.left_source, args.right_source}.issubset(sources):
            parser.error("camera settings are for another operating system. Rerun sbs_setup.py on this computer.")
        camera_key = str.casefold if windows else os.path.realpath
        left, right = (camera_key(path) for path in (args.left, args.right))
        if left == right:
            parser.error("choose two different cameras")
    if args.sink == "kms" and windows:
        parser.error("use --sink preview on Windows. Direct KMS output runs on the Orange Pi.")
    if args.sink == "kms" and not (args.connector or args.connector_id):
        parser.error("--sink kms requires --connector or --connector-id from modetest -M rockchip -c")
    if args.sink != "kms" and (args.connector or args.connector_id):
        parser.error("--connector and --connector-id require --sink kms")
    if args.connector:
        try:
            port = next((port for port in discover_display_ports() if port.name == args.connector), None)
        except ProbeError as error:
            parser.error(f"could not detect {args.connector}: {error}")
        if not port or not port.sbs_refresh_rates:
            parser.error(f"{args.connector} must be connected and advertise 3840x1080. Check Full SBS mode.")
        args.connector_id = port.connector_id
    return args


def build_pipeline(args):
    eye_caps = f"width={EYE_WIDTH},height={HEIGHT},framerate={args.fps}"
    output_caps = f"width={2 * EYE_WIDTH},height={HEIGHT},framerate={args.fps}"
    leaky_queue = ["queue", "max-size-buffers=2", "max-size-bytes=0", "max-size-time=0", "leaky=downstream"]
    buffer_limit = [f"num-buffers={args.frames}"] if args.frames is not None else []

    pipeline = [
        "compositor", "name=sbs", "background=black", "sink_0::xpos=0", f"sink_1::xpos={EYE_WIDTH}",
        "!", f"video/x-raw,format={MIX_FORMAT},{output_caps},pixel-aspect-ratio=1/1",
        "!", "videoconvert", "!", f"video/x-raw,{output_caps},pixel-aspect-ratio=1/1", "!",
    ]
    if args.sink == "kms":
        pipeline.extend([
            "kmssink", "driver-name=rockchip", f"connector-id={args.connector_id}",
            "force-modesetting=true", "can-scale=false", "restore-crtc=true", "sync=true",
        ])
    elif args.sink == "preview" and sys.platform == "win32":
        pipeline.extend([
            "d3d11videosink", "fullscreen-toggle-mode=property+alt-enter", "fullscreen=true",
            "force-aspect-ratio=true", "sync=true",
        ])
    elif args.sink == "preview":
        pipeline.extend(["autovideosink", "sync=true"])
    else:
        pipeline.extend(["fakesink", "sync=true"])

    cameras = ((args.left, args.left_source), (args.right, args.right_source))
    for index, (device, source) in enumerate(cameras):
        if device:
            device_property = "device" if source == "v4l2src" else "device-path"
            pipeline.extend([
                source, f"{device_property}=" + json.dumps(device, ensure_ascii=False), *buffer_limit, "!",
            ])
            if args.format == "mjpeg":
                pipeline.extend([
                    f"image/jpeg,{eye_caps}", "!", *leaky_queue, "!",
                    "jpegparse", "!", args.jpeg_decoder, "!",
                ])
            else:
                pipeline.extend([f"video/x-raw,format=YUY2,{eye_caps}", "!", *leaky_queue, "!"])
            pipeline.extend(["videoconvert", "!", f"video/x-raw,format={MIX_FORMAT}", "!"])
        else:
            pattern, label = (("smpte", "LEFT"), ("ball", "RIGHT"))[index]
            pipeline.extend([
                "videotestsrc", "is-live=true", f"pattern={pattern}", *buffer_limit, "!",
                f"video/x-raw,format={MIX_FORMAT},{eye_caps},pixel-aspect-ratio=1/1", "!",
                "textoverlay", f"text={label}", 'font-desc="Sans Bold 64"',
                "halignment=center", "valignment=top", "shaded-background=true", "!",
                *leaky_queue, "!",
            ])
        pipeline.extend([f"sbs.sink_{index}"])

    return pipeline


def main():
    args = parse_args()
    launcher = shutil.which("gst-launch-1.0")
    if not launcher:
        print("gst-launch-1.0 was not found on PATH. See README.md for setup.", file=sys.stderr)
        return 1

    command = [launcher, "-e"]
    if args.verbose:
        command.append("-v")
    command.extend(build_pipeline(args))

    if os.name == "posix":
        # Let gst-launch receive terminal signals and restore the display itself.
        os.execv(launcher, command)
    try:
        return subprocess.run(command, check=False).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
