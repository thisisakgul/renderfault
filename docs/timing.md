# Optional exact packet cadence

The normal checker uses average frame rate. A 2-second, 48-packet example has
average 24fps but 1/48- and 3/48-second presentation gaps; it passes the
metadata check. The timing command rejects it. The regression fixture
uses a generated no-B-frame MP4 with a 48 Hz video track and a known
sample timing table: 48 durations alternating 1 and 3 ticks. Only the
fixture's timing table is changed; media payload bytes are unchanged.

`renderfault-timing input.mp4 --profile profile.json`

The checker uses FFprobe, a private snapshot, output and time limits and Linux
resource bounds. It requires one non-cover video stream and a packet count
matching FFprobe's declared frame count (at least 2), integer PTS/durations,
and an integral target period in stream ticks. It sorts PTS so B-frame
decode order is not erroneously treated as presentation order.

0 all gaps and durations match; 1 discrepancy; 2 invalid profile;
3 missing/unsupported/operational measurement (including output cap).
1 MiB native JSON output cap and 20s wall budget constrain long/dense
files. A synthetic 125s/24fps 3,000-packet sample passed. Independent review
reported 400s/30fps exceeded the output cap; a separate synthetic
400s/30fps 12,000-packet sample reproduced PROBE_OUTPUT_LIMIT on
Linux with FFprobe 7.1.6. This is not a universal time
threshold. Fail closed rather than sample a partial output.

This does not decode frames, prove one frame per packet, identify duplicated
visual content, validate edit-list playback interpretation, or guarantee
constant frame rate across all containers. The timing report is separate from
the ordinary metadata harness observation schema.
