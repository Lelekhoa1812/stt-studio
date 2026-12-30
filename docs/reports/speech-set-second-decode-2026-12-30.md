# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| forward small sequential | 18.3% | 16.0% | 16.0% | 38 / 237 |
| forward small batched | 11.6% | 8.0% | 8.0% | 19 / 237 |
| forward small second-decode | 11.6% | 8.0% | 8.0% | 19 / 237 |
| forward large-v3-turbo sequential | 10.0% | 6.3% | 6.3% | 15 / 237 |
| forward large-v3-turbo batched | 8.7% | 5.1% | 5.1% | 12 / 237 |
| forward large-v3-turbo second-decode | 10.0% | 6.3% | 6.3% | 15 / 237 |
| reversed small sequential | 9.1% | 6.8% | 6.8% | 16 / 237 |
| reversed small batched | 14.5% | 12.2% | 12.2% | 29 / 237 |
| reversed small second-decode | 9.1% | 6.8% | 6.8% | 16 / 237 |
| reversed large-v3-turbo sequential | 10.4% | 6.8% | 6.8% | 16 / 237 |
| reversed large-v3-turbo batched | 9.1% | 5.5% | 5.5% | 13 / 237 |
| reversed large-v3-turbo second-decode | 10.4% | 6.8% | 6.8% | 16 / 237 |

## Differences per clip (numbers normalised)

### All ten clips in order (`long-meeting`)

- forward small sequential: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; action items anika books the room joaquin updates the roadmap and mei lin sends the notes to the lisbon group before noon on monday -> (nothing); p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg; lock -> log
- forward small batched: postgresql -> postgar sql; karen -> karin; costs -> casts; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> maelyn; p99 -> page 99; bay b -> baby; passcode -> pass code; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg
- forward small second-decode: postgresql -> postgar sql; karen -> karin; costs -> casts; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> maelyn; p99 -> page 99; bay b -> baby; passcode -> pass code; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg
- forward large-v3-turbo sequential: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg
- forward large-v3-turbo batched: aanya -> anya; linh dmitri -> lynn dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; ffmpeg -> fmpeg
- forward large-v3-turbo second-decode: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg

### All ten clips, reversed order (`long-meeting-reversed`)

- reversed small sequential: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- reversed small batched: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; 240 milliseconds -> 240ms; p99 -> page 99; mei lin -> maylin; linh dmitri -> lin dimitri; aanya -> anya; can someone check the gdpr retention policy before the audit -> (nothing); karen -> karin
- reversed small second-decode: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- reversed large-v3-turbo sequential: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
- reversed large-v3-turbo batched: nguyen okonkwo -> when okonko; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylynn; linh dmitri -> lynn dimitri; aanya -> anya; raghunathan -> ragunathan
- reversed large-v3-turbo second-decode: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
