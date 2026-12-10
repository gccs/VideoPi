# VideoCombiner development log

## 0.2.1 December 10, 2026

- Start Windows video previews in borderless fullscreen while preserving the side-by-side aspect ratio. Alt+Enter switches between fullscreen and windowed mode.

## 0.2.0 December 10, 2026

- Added a local setup wizard for left and right USB camera assignment, common 1080p capture modes, and saved settings.
- Added Windows USB detection and live desktop preview using the capture source reported by GStreamer. On Orange Pi Linux, the wizard also discovers compatible DisplayPort outputs and optional Rockchip JPEG decoding.
- Added `--version` to the wizard and launcher and documented the separate PowerShell and Orange Pi commands.
- Validated Windows setup with two USB cameras. Both supplied live 1080p frames, and the combined stream negotiated 3840×1080 at 30 fps. Checked the Linux setup path with simulated devices.

## 0.1.0 December 10, 2026

- Published the initial GStreamer demo with labeled test patterns, two USB camera inputs, and 3840×1080 side-by-side output.
