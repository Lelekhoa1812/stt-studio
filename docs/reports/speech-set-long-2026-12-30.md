# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| small sequential | 18.3% | 16.0% | 16.0% | 38 / 237 |
| small batched | 11.6% | 8.0% | 8.0% | 19 / 237 |
| large-v3 sequential | 10.8% | 7.2% | 7.2% | 17 / 237 |
| large-v3 batched | 8.7% | 5.9% | 5.9% | 14 / 237 |
| large-v3-turbo sequential | 10.0% | 6.3% | 6.3% | 15 / 237 |
| large-v3-turbo batched | 8.7% | 5.1% | 5.1% | 12 / 237 |

## Differences per clip (numbers normalised)

### All ten clips in order, one recording (`long-meeting`)

- small sequential: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; action items anika books the room joaquin updates the roadmap and mei lin sends the notes to the lisbon group before noon on monday -> (nothing); p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg; lock -> log
- small batched: postgresql -> postgar sql; karen -> karin; costs -> casts; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> maelyn; p99 -> page 99; bay b -> baby; passcode -> pass code; nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg
- large-v3 sequential: postgresql -> postgar sql; aanya -> anya; line tomorrow morning linh dmitri -> library lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> (nothing); nguyen okonkwo -> when akonko; ffmpeg -> fmpeg
- large-v3 batched: postgresql -> postgar sql; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; ffmpeg -> fmpeg
- large-v3-turbo sequential: kubernetes -> cuban eats; aanya -> anya; linh dmitri -> lin dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when okonko; diarizer -> diariser; ffmpeg -> fmpeg
- large-v3-turbo batched: aanya -> anya; linh dmitri -> lynn dimitri; mei lin -> malin; p99 -> page 99; bay b -> baby; nguyen okonkwo -> when akonko; ffmpeg -> fmpeg
