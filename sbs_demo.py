#!/usr/bin/env python3
"""Launch a local GStreamer demo for two 1080p inputs and one SBS output."""

import argparse
from fractions import Fraction
import json
import os
import shutil
import subprocess
import sys


EYE_WIDTH = 1920
HEIGHT = 1080
MIX_FORMAT = "NV12"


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


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", metavar="DEVICE", help="left V4L2 camera path")
    parser.add_argument("--right", metavar="DEVICE", help="right V4L2 camera path")
    parser.add_argument("--fps", type=frame_rate, default="60", help="pipeline frame rate (default 60)")
    parser.add_argument("--format", choices=("mjpeg", "yuy2"), default="mjpeg", help="camera format")
    parser.add_argument("--jpeg-decoder", choices=("jpegdec", "mppjpegdec"), default="jpegdec")
    parser.add_argument("--sink", choices=("preview", "kms", "fake"), default="preview")
    parser.add_argument("--connector-id", type=positive_int, help="Rockchip DRM connector for --sink kms")
    parser.add_argument("--frames", type=positive_int, help="stop after this many source buffers per eye")
    parser.add_argument("--verbose", action="store_true", help="show negotiated GStreamer caps")
    args = parser.parse_args()

    if bool(args.left) != bool(args.right):
        parser.error("provide both --left and --right, or omit them for test patterns")
    if args.left and os.path.realpath(args.left) == os.path.realpath(args.right):
        parser.error("choose two different cameras")
    if args.sink == "kms" and args.connector_id is None:
        parser.error("--sink kms requires --connector-id from modetest -M rockchip -c")
    if args.sink != "kms" and args.connector_id is not None:
        parser.error("--connector-id requires --sink kms")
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
    elif args.sink == "preview":
        pipeline.extend(["autovideosink", "sync=true"])
    else:
        pipeline.extend(["fakesink", "sync=true"])

    for index, device in enumerate((args.left, args.right)):
        if device:
            pipeline.extend([
                "v4l2src", "device=" + json.dumps(device, ensure_ascii=False), *buffer_limit, "!",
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
