# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| forward small conditioning-on | 18.3% | 16.0% | 16.0% | 38 / 237 |
| forward small conditioning-off | 9.1% | 6.8% | 6.8% | 16 / 237 |
| forward large-v3-turbo conditioning-on | 10.0% | 6.3% | 6.3% | 15 / 237 |
| forward large-v3-turbo conditioning-off | 10.8% | 7.2% | 7.2% | 17 / 237 |
| reversed small conditioning-on | 9.1% | 6.8% | 6.8% | 16 / 237 |
| reversed small conditioning-off | 10.4% | 8.0% | 8.0% | 19 / 237 |
| reversed large-v3-turbo conditioning-on | 10.4% | 6.8% | 6.8% | 16 / 237 |
| reversed large-v3-turbo conditioning-off | 10.4% | 6.8% | 6.8% | 16 / 237 |

## Differences per clip (numbers normalised)

### All ten clips in order (`long-meeting`)

- forward small conditioning-on: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; action items anika books the room joaquin updates the roadmap and mei lin sends the notes to the lisbon group before noon on monday -> (nothing); p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg; lock -> log
- forward small conditioning-off: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; 240 milliseconds -> 240ms; p99 -> page 99; bay b -> baby; nguyen okonkwo -> a conco; diarizer -> diariser; ffmpeg check -> fmpgcheck
- forward large-v3-turbo conditioning-on: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg
- forward large-v3-turbo conditioning-off: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> maylin; p99 -> page 99; 9 30 -> 930; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg

### All ten clips, reversed order (`long-meeting-reversed`)

- reversed small conditioning-on: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> ania
- reversed small conditioning-off: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fnpeg; bay b -> baby; in code is -> encoders; p99 -> page 99; mei lin -> malin; linh dmitri -> lin dimitri; aanya -> anya; priya raghunathan -> maria ragunathan; mateo -> matteo
- reversed large-v3-turbo conditioning-on: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
- reversed large-v3-turbo conditioning-off: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg; bay b -> baby; p99 -> page 99; mei lin -> maylin; linh dmitri -> lynn dimitri; aanya -> anya; kubernetes -> cuban eats; raghunathan -> ragunathan
