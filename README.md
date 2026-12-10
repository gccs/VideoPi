# VideoCombiner demo

The demo runs locally with Python 3 and GStreamer. It places two 1920×1080 sources side by side in a single 3840×1080 frame. With the camera arguments omitted, the demo shows color bars labeled **LEFT** and a moving ball labeled **RIGHT**. It can open a desktop preview or send the frame directly to the glasses through the Orange Pi's USB-C DisplayPort output. [Preview of the test pattern](sbs-preview.png)

## Preview without cameras

The desktop preview runs from PowerShell with Python and GStreamer on `PATH`.

```powershell
python sbs_demo.py --sink preview --frames 300
```

On Linux, use `python3`. The preview window can scale to fit the desktop. To check pipeline negotiation without a display, use `--sink fake --frames 90 --verbose`. The sink caps should report 3840×1080 at the requested frame rate.

## Run on the Orange Pi

On a Debian-based Orange Pi image, install the GStreamer tools and plugins, camera utilities, and `modetest`. [Debian GStreamer packages](https://packages.debian.org/bookworm/gstreamer1.0-plugins-bad) · [Debian DRM tools](https://packages.debian.org/bookworm/libdrm-tests)

```bash
sudo apt update
sudo apt install python3 gstreamer1.0-tools gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-x \
  fonts-dejavu-core libdrm-tests v4l-utils
gst-inspect-1.0 kmssink
```

Connect the glasses to the board's USB-C **DisplayPort** port and select Full SBS on the glasses. From a Linux text console with access to the DRM device, find the connected DisplayPort connector and confirm that it advertises 3840×1080. Direct KMS output requires control of the DRM device, so use a console session where a desktop compositor has released it. [Orange Pi board diagram](https://orangepi.net/wp-content/uploads/2023/07/OrangePi_5_Plus_RK3588_user-manual_v1.5.1.pdf#page=15) · [GStreamer KMS sink](https://gstreamer.freedesktop.org/documentation/kms/index.html)

```bash
modetest -M rockchip -c
```

Set `DP_CONNECTOR` to that connector's numeric ID. The `123` below is an example. Run the pattern first and check that each eye sees its own label. Press Ctrl+C to stop.

```bash
DP_CONNECTOR=123
python3 sbs_demo.py --sink kms --connector-id "$DP_CONNECTOR" --verbose
```

While the demo is running, use `modetest -M rockchip -p` from a second terminal to check the active display mode. The `--fps` option sets the pipeline rate. Stock `kmssink` chooses the first advertised mode that matches the output dimensions, so confirm the active refresh separately. [GStreamer mode selection](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-plugins-bad/sys/kms/gstkmssink.c)

Check the available camera nodes and formats. The nodes in the example are placeholders. Substitute the capture nodes for your two cameras, or use persistent paths under `/dev/v4l/by-id/` when available.

```bash
v4l2-ctl --list-devices
v4l2-ctl --device /dev/video0 --list-formats-ext
v4l2-ctl --device /dev/video2 --list-formats-ext
python3 sbs_demo.py --sink kms --connector-id "$DP_CONNECTOR" \
  --left /dev/video0 --right /dev/video2 --format mjpeg --fps 60 --verbose
```

Both cameras must advertise the selected 1920×1080 format and rate. Use `--fps 60000/1001` if both advertise 59.94 fps, or use `--fps 30` to check operation at a lower capture rate. If the board image provides `mppjpegdec`, confirm it with `gst-inspect-1.0 mppjpegdec` and try `--jpeg-decoder mppjpegdec` for hardware JPEG decode. The default is software JPEG decode. `--format yuy2` selects raw camera input and requires more USB bandwidth.

This demo uses GStreamer's software compositor and shallow input queues. Use the [development plan](DEVELOPMENT_PLAN.md) for the on-device checks for frame drops, inter-eye timing, and scene-to-display latency.
