# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| small sequential | 9.1% | 6.8% | 6.8% | 16 / 237 |
| small batched | 14.5% | 12.2% | 12.2% | 29 / 237 |
| large-v3 sequential | 12.4% | 9.3% | 9.3% | 22 / 237 |
| large-v3 batched | 12.9% | 9.3% | 9.3% | 22 / 237 |
| large-v3-turbo sequential | 10.4% | 6.8% | 6.8% | 16 / 237 |
| large-v3-turbo batched | 9.1% | 5.5% | 5.5% | 13 / 237 |

## Differences per clip (numbers normalised)

### All ten clips, reversed order, one recording (`long-meeting-reversed`)

- small sequential: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- small batched: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; 240 milliseconds -> 240ms; p99 -> page 99; mei lin -> maylin; linh dmitri -> lin dimitri; aanya -> anya; can someone check the gdpr retention policy before the audit -> (nothing); karen -> karin
- large-v3 sequential: nguyen okonkwo -> when akonko; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania; postgresql -> postgar sql; (nothing) -> thank you for watching see you next time
- large-v3 batched: nguyen okonkwo -> when akonko; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lin dimitri; aanya -> anya; but the oauth callback still fails for users on safari -> (nothing)
- large-v3-turbo sequential: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
- large-v3-turbo batched: nguyen okonkwo -> when okonko; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylynn; linh dmitri -> lynn dimitri; aanya -> anya; raghunathan -> ragunathan
