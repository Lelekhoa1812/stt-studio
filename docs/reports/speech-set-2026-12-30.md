# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| small | 8.7% | 6.3% | 6.3% | 15 / 237 |
| large-v3 | 9.1% | 5.5% | 5.5% | 13 / 237 |
| large-v3-turbo | 9.1% | 5.5% | 5.5% | 13 / 237 |
| parakeet | 9.1% | 6.8% | 6.8% | 16 / 237 |
| qwen | 19.1% | 10.1% | 10.1% | 24 / 237 |

## Differences per clip (numbers normalised)

### Names, money and a date (`budget-names`)

- small: none
- large-v3: none
- large-v3-turbo: raghunathan -> ragunathan
- parakeet: raghunathan -> ragunathan
- qwen: raghunathan -> ragunathan

### Technical terms, UK voice (`migration-acronyms`)

- small: postgresql -> post gar sql
- large-v3: none
- large-v3-turbo: none
- parakeet: postgresql 16 -> postgres ql16
- qwen: oauth -> o auth

### Amounts written as digits, Australian voice (`spend-numbers`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: none

### Acronyms, Irish voice (`compliance-irish`)

- small: kubernetes -> cuban eats
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: siobhan -> shavon; kubernetes -> cubanese

### Places and a Wi-Fi name, Indian voice (`office-indian`)

- small: aanya -> ania
- large-v3: aanya -> anya
- large-v3-turbo: aanya -> anya
- parakeet: aanya -> anya
- qwen: aanya -> anja

### Vietnamese and Kenyan names, South African voice (`pricing-south-african`)

- small: linh dmitri -> lin dimitri
- large-v3: linh dmitri -> lin dimitri
- large-v3-turbo: linh dmitri -> lin dimitri
- parakeet: linh dmitri -> lin dimitri
- qwen: linh dmitri -> lin dimitri

### Action items, fast (`action-items-fast`)

- small: none
- large-v3: mei lin -> malin
- large-v3-turbo: mei lin -> maylin
- parakeet: mei lin -> maylin
- qwen: roadmap -> road map; mei lin -> maylin

### Metrics and units, fast (`latency-fast`)

- small: p99 -> page 99
- large-v3: p99 -> page 99
- large-v3-turbo: p99 -> page 99
- parakeet: p99 -> page 99
- qwen: p99 -> page ninety nine

### Times, room and dial-in codes (`meeting-logistics`)

- small: bay b -> baby
- large-v3: bay b -> baby; in -> and
- large-v3-turbo: bay b -> baby
- parakeet: bay b -> bb
- qwen: bay b -> bb

### Surnames and release gates, fast Indian voice (`release-gates-fast`)

- small: nguyen okonkwo -> when akonko; ffmpeg -> fimpeg
- large-v3: nguyen okonkwo -> when akonko; ffmpeg -> fmpeg
- large-v3-turbo: nguyen okonkwo -> when okonko; ffmpeg -> fmpeg
- parakeet: nguyen okonkwo -> when akonco; diarizer -> diorizer; ffmpeg -> feg
- qwen: nguyen okonkwo -> when aconco; diarizer pin -> diary is up in; ffmpeg -> fmpg
