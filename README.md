# VideoCombiner demo

The demo runs locally with Python 3 and GStreamer. It places two 1920×1080 sources side by side in a single 3840×1080 frame. With the camera arguments omitted, the demo shows color bars labeled **LEFT** and a moving ball labeled **RIGHT**. It can open a desktop preview or send the frame directly to the glasses through the Orange Pi's USB-C DisplayPort output. [Preview of the test pattern](sbs-preview.png)

## Configure cameras on Windows

Connect both USB cameras and run the wizard from PowerShell. Use `python`, the command shown in the Windows examples. Python and the GStreamer runtime tools, including `gst-device-monitor-1.0` and `gst-launch-1.0`, must be on `PATH`. [GStreamer for Windows](https://gstreamer.freedesktop.org/documentation/installing/on-windows.html)

```powershell
python sbs_setup.py --list
python sbs_setup.py
python sbs_demo.py --config
```

The wizard lists each camera's USB instance and the 1080p frame rates it advertises. If both cameras have the same name, connect the left camera by itself and run `--list` to identify its USB instance, then reconnect the right camera and run setup. Keep the cameras on the same USB ports after setup. Windows settings are stored in `%LOCALAPPDATA%\VideoCombiner\sbs.json`.

Windows capture uses the GStreamer Media Foundation source when it exposes a usable mode and uses Kernel Streaming for devices listed only through that provider. Direct DisplayPort output to the glasses is configured on the Orange Pi. [GStreamer Media Foundation source](https://gstreamer.freedesktop.org/documentation/mediafoundation/mfvideosrc.html)

## Preview without cameras

On Windows, both the live preview and the test pattern open in borderless fullscreen and preserve the side-by-side aspect ratio. Press **Alt+Enter** to switch to a window or **Alt+F4** to close the preview. The preview uses GStreamer's Direct3D 11 sink. [GStreamer Direct3D 11 sink](https://gstreamer.freedesktop.org/documentation/d3d11/d3d11videosink.html)

```powershell
python sbs_demo.py --sink preview --frames 300
```

On Linux, use `python3`. To check pipeline negotiation without a display, use `--sink fake --frames 90 --verbose`. The sink caps should report 3840×1080 at the requested frame rate.

## Run on the Orange Pi

On a Debian-based Orange Pi image, install the GStreamer tools and plugins, camera utilities, and `modetest`. [Debian GStreamer packages](https://packages.debian.org/bookworm/gstreamer1.0-plugins-bad) · [Debian DRM tools](https://packages.debian.org/bookworm/libdrm-tests)

```bash
sudo apt update
sudo apt install python3 gstreamer1.0-tools gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-x \
  fonts-dejavu-core libdrm-tests v4l-utils
gst-inspect-1.0 kmssink
```

### Configure cameras and output

On the Orange Pi, connect both USB cameras and run the local setup wizard. The wizard lists the camera names, USB ports, and supported capture modes. Assign the left and right camera, then select a shared 1080p mode at 30 or 60 fps, including 29.97 or 59.94 fps when advertised. Choose a JPEG decoder and desktop preview or a connected DisplayPort output. Direct output appears when the glasses advertise 3840×1080 in Full SBS mode.

```bash
python3 sbs_setup.py
python3 sbs_demo.py --config
```

If the cameras have identical names, connect the left camera by itself and run `python3 sbs_setup.py --list` to identify its USB port. Reconnect the right camera to its own port and run the wizard. Setup prefers persistent `/dev/v4l/by-path/` links so the assignments follow the physical ports even when `/dev/video*` numbers change. [Linux V4L2 device naming](https://www.kernel.org/doc/html/latest/userspace-api/media/v4l/open.html)

Settings are saved in `~/.config/videocombiner/sbs.json` by default, or under `$XDG_CONFIG_HOME` if set. Rerun setup to change them. Both commands take `--config FILE` to use a different location. To test capture with the saved settings and without opening a display, run `python3 sbs_demo.py --config --sink fake --frames 120 --verbose`. The camera frame rate is independent of the glasses' display refresh. Advertised camera modes still need a simultaneous capture test on the shared USB bus.

### Test the glasses or configure manually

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
