# Fixture coverage

Default nine: reference, non_square_pixels, wrong_width, wrong_fps,
short_duration, missing_audio, wrong_sample_rate, mono_audio, unreadable.

Extended seven: healthy_solid (different picture/test tone), healthy_encoding
(different preset/test tone), multiple_defects (dimensions/SAR/avg FPS/audio
rate/channels), short_silent (duration/audio count), audio_only (no video),
two_audio (extra stream), two_video (extra stream).

Orientation two: rotated_tag and mirrored_tag stream-copy the reference
with a 90-degree rotation or horizontal mirror. Coded dimensions and compressed
packets are unchanged. The checker requires absent or exact identity MOV
display matrix; nonidentity fails, malformed/duplicate yields unmeasurable
metadata. This is FFprobe-exposed matrix data, not every player transform.
Use FFmpeg supporting -display_rotation/-display_hflip.

A cardinality mismatch skips dependent per-track rules but the cardinality
rule fails. Manifest expectations are hand-authored; direct FFprobe
observations and tests form an independent oracle. All assets are generated
test patterns, test tones, or fixed non-media bytes. No actual music or
personal media. Different FFmpeg builds may produce different byte hashes,
so the manifest is generated locally. Use a new directory on every run.
