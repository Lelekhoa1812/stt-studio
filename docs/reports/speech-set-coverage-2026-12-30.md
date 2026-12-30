# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| forward small baseline | 18.3% | 16.0% | 16.0% | 38 / 237 |
| forward small + coverage | 18.3% | 16.0% | 16.0% | 38 / 237 |
| forward large-v3-turbo baseline | 10.0% | 6.3% | 6.3% | 15 / 237 |
| forward large-v3-turbo + coverage | 10.0% | 6.3% | 6.3% | 15 / 237 |
| reversed small baseline | 9.1% | 6.8% | 6.8% | 16 / 237 |
| reversed small + coverage | 9.1% | 6.8% | 6.8% | 16 / 237 |
| reversed large-v3-turbo baseline | 10.4% | 6.8% | 6.8% | 16 / 237 |
| reversed large-v3-turbo + coverage | 10.4% | 6.8% | 6.8% | 16 / 237 |

## Differences per clip (numbers normalised)

### All ten clips in order (`long-meeting`)

- forward small baseline: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; action items anika books the room joaquin updates the roadmap and mei lin sends the notes to the lisbon group before noon on monday -> (nothing); p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg; lock -> log
- forward small + coverage: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; action items anika books the room joaquin updates the roadmap and mei lin sends the notes to the lisbon group before noon on monday -> (nothing); p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg; lock -> log
- forward large-v3-turbo baseline: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg
- forward large-v3-turbo + coverage: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg

### All ten clips, reversed order (`long-meeting-reversed`)

- reversed small baseline: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- reversed small + coverage: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- reversed large-v3-turbo baseline: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
- reversed large-v3-turbo + coverage: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
