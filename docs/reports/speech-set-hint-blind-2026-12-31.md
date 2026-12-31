# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| small | 7.9% | 5.5% | 5.5% | 13 / 237 |
| large-v3 | 9.1% | 5.5% | 5.5% | 13 / 237 |
| large-v3-turbo | 10.4% | 6.8% | 6.8% | 16 / 237 |
| parakeet | 9.1% | 6.8% | 6.8% | 16 / 237 |
| qwen | 16.2% | 10.1% | 10.1% | 24 / 237 |

## Differences per clip (numbers normalised)

### Names, money and a date (`budget-names`)

- small: none
- large-v3: none
- large-v3-turbo: raghunathan -> ragunathan
- parakeet: raghunathan -> ragunathan
- qwen: raghunathan -> ragunathan

### Technical terms, UK voice (`migration-acronyms`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: postgresql 16 -> postgres ql16
- qwen: none

### Amounts written as digits, Australian voice (`spend-numbers`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: none

### Acronyms, Irish voice (`compliance-irish`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: siobhan -> shavon; kubernetes -> cuban needs

### Places and a Wi-Fi name, Indian voice (`office-indian`)

- small: aanya -> ania
- large-v3: aanya -> anya
- large-v3-turbo: wi fi -> wifi; aanya -> anya
- parakeet: aanya -> anya
- qwen: aanya -> anja

### Vietnamese and Kenyan names, South African voice (`pricing-south-african`)

- small: linh dmitri -> lin dimitri
- large-v3: linh dmitri -> lin dimitri
- large-v3-turbo: linh dmitri -> lin dimitri
- parakeet: linh dmitri -> lin dimitri
- qwen: linh dmitri -> lin dmitry

### Action items, fast (`action-items-fast`)

- small: mei lin -> maylin
- large-v3: mei lin -> malin
- large-v3-turbo: mei lin -> maylin
- parakeet: mei lin -> maylin
- qwen: roadmap -> road map; mei lin -> maylin

### Metrics and units, fast (`latency-fast`)

- small: p99 -> page 99
- large-v3: p99 -> page 99
- large-v3-turbo: p99 -> page 99
- parakeet: p99 -> page 99
- qwen: p99 -> page 99

### Times, room and dial-in codes (`meeting-logistics`)

- small: bay b -> baby
- large-v3: bay b -> baby
- large-v3-turbo: bay b -> baby
- parakeet: bay b -> bb
- qwen: bay b -> bb; in code -> encode

### Surnames and release gates, fast Indian voice (`release-gates-fast`)

- small: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fimpeg
- large-v3: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg
- large-v3-turbo: nguyen okonkwo -> when akonko; diarizer -> diariser; ffmpeg -> fmpeg
- parakeet: nguyen okonkwo -> when akonco; diarizer -> diorizer; ffmpeg -> feg
- qwen: nguyen okonkwo -> when aconco; diarizer pin -> diary is up in; ffmpeg -> pmp
