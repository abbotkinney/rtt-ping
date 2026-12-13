# Android app

Native Android shell for RTT Ping.

Implemented:
- HTTPS-only SDR WebView with JavaScript enabled for real SDR interfaces, but file access, content access and insecure mixed content disabled.
- Paired Bluetooth Classic device picker and RFCOMM SPP connection.
- Sends the existing daemon serial command format: PING <sf> followed by newline.
- Displays JSON response lines emitted by rtt_ping.py --spp.

Open this directory in Android Studio, or build with Gradle. Pair the SPP radio/bridge in Android Settings before connecting.

This app does not bundle Python, start RTL-SDR/HackRF processes, or claim direct USB SDR support. The RF daemon runs on a companion Linux/Termux host; the SPP device must bridge to its configured RFCOMM serial port. No SDR website is preconfigured; enter the actual HTTPS URL of your receiver.
