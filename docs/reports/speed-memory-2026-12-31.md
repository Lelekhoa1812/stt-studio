# Speed and memory of the local models

Apple M5 Pro, 48 GB. 163 s of synthetic speech, beam size 5, voice-activity detection on.

| Model | Load | Transcribe (warm) | Times real time | Peak memory |
| --- | --- | --- | --- | --- |
| small | 0.5 s | 21.8 s | 7.5x | 1.3 GB |
| large-v3 | 64.8 s | 224.4 s | 0.7x | 5.8 GB |
| large-v3-turbo | 13.0 s | 46.8 s | 3.5x | 2.3 GB |
| parakeet | 1.1 s | 1.2 s | 139.0x | 7.0 GB |
| qwen | 0.0 s | 9.5 s | 17.1x | 3.4 GB |

Peak memory is the whole process: the app's Python libraries and the model.

The 1-minute load was 2.4 when the run started and about 10 to 13 during and after it. The harness checks load only at
the start, and some of that load is the run itself, so treat the times as one run on a shared machine, not a benchmark.
Peak memory does not depend on load.
