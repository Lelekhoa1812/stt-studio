# Speech set: FreeRouter-hosted models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| fish | 11.6% | 8.0% | 8.0% | 19 / 237 |
| elevenlabs | 18.3% | 10.1% | 10.1% | 24 / 237 |
| elevenlabs-en | 18.3% | 10.1% | 10.1% | 24 / 237 |

## Differences per clip (numbers normalised)

### Names, money and a date (`budget-names`)

- fish: raghunathan -> ragunathan
- elevenlabs: none
- elevenlabs-en: none

### Technical terms, UK voice (`migration-acronyms`)

- fish: none
- elevenlabs: none
- elevenlabs-en: none

### Amounts written as digits, Australian voice (`spend-numbers`)

- fish: none
- elevenlabs: none
- elevenlabs-en: none

### Acronyms, Irish voice (`compliance-irish`)

- fish: kubernetes -> cuban needs
- elevenlabs: kubernetes -> cuba needs
- elevenlabs-en: kubernetes -> cuba needs

### Places and a Wi-Fi name, Indian voice (`office-indian`)

- fish: aanya -> anja
- elevenlabs: aanya -> anya
- elevenlabs-en: aanya -> anya

### Vietnamese and Kenyan names, South African voice (`pricing-south-african`)

- fish: linh dmitri -> lynn dimitri
- elevenlabs: linh dmitri -> lynn dimitri
- elevenlabs-en: linh dmitri -> lynn dimitri

### Action items, fast (`action-items-fast`)

- fish: anika -> annika; mei lin -> meilin
- elevenlabs: mei lin -> meilin
- elevenlabs-en: mei lin -> meilin

### Metrics and units, fast (`latency-fast`)

- fish: (nothing) -> speak fast; p99 -> page 99
- elevenlabs: p99 -> page 99
- elevenlabs-en: p99 -> page 99

### Times, room and dial-in codes (`meeting-logistics`)

- fish: none
- elevenlabs: 9 30 -> 39; 12 -> the twelfth of; 4471 -> 4400 and seventy one; 0829 -> 19
- elevenlabs-en: 9 30 -> 39; 12 -> the twelfth of; 4471 -> 4400 and seventy one; 0829 -> 19

### Surnames and release gates, fast Indian voice (`release-gates-fast`)

- fish: nguyen okonkwo -> wen akong koh; diarizer -> dye riser; ffmpeg -> fmpac
- elevenlabs: nguyen okonkwo -> when oconko; diarizer -> diarize a; ffmpeg -> mpeg
- elevenlabs-en: nguyen okonkwo -> when oconko; diarizer -> diarize a; ffmpeg -> mpeg
