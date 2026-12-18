# PS4Debug auto-start status — Firmware 14.04

**Status: safely disabled pending verified compatibility.**

The shared KAZANOVA page has an automatic PS4Debug flow for older routes that register `window.kzRegisterDebugLauncher`. The standalone `g2all/1404/index.html` route does not register this launcher and uses a separate AF_UNIX chain.

The bundled `g2all/ps4debug-NG.bin` and `PS4DEBUG_1402_README.txt` document the existing integration around older firmware/14.02. The official GoldHEN/ps4debug README currently lists tested/supported firmware through 12.02 and does not list 14.04.

Do not reuse the bundled 14.02 binary in the 14.04 chain. A future upstream release must explicitly list 14.04 and the host needs a loader compatible with the 14.04 runtime before automatic loading can be enabled.
