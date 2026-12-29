# Worked delivery example

In a local Linux run on 2026-12-29, the installed alpha wheel checked a generated
125-second 1080×1920, 24 fps test pattern with stereo 48 kHz diagnostic tone.
A stream-copy variant was 124.01 seconds. The included profile requires 125
seconds with a tolerance of 0.05 seconds.

| Sample | Metadata contract | Packet cadence | Median metadata | Median cadence |
| --- | --- | --- | ---: | ---: |
| 125 s, 33,012,112 bytes | Pass | Pass: 3,000 packets | 0.220 s | 0.380 s |
| 124.01 s, 32,742,996 bytes | Fail: duration only | Pass: 2,976 packets | 0.227 s | 0.335 s |

Three repetitions each, Python 3.12.16, FFmpeg/FFprobe 7.1.6, synthetic data only.
The timings include wrapper execution and file snapshot, not encoding or a
full frame decode. They describe this host and fixture, not a performance SLA.
The short sample illustrates why the optional cadence check does not replace
the metadata contract.

To use the profile on an authorized local delivery:

```sh
renderfault-check ./delivery.mp4 --profile examples/portrait-125s.json
renderfault-timing ./delivery.mp4 --profile examples/portrait-125s.json
```

Inspect both status and rule codes rather than treating playability as proof
of compliance. A successful check does not validate picture quality, loudness,
AV sync, decoded frame integrity, creative continuity, or all possible timing
defects. A real workflow needs additional independent checks for those.
