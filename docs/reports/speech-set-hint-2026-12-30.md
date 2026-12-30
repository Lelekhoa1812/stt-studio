# Speech set: local models on the same ten clips

| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |
| --- | --- | --- | --- | --- |
| small | 4.6% | 2.1% | 2.1% | 5 / 237 |
| large-v3 | 5.8% | 2.1% | 2.1% | 5 / 237 |
| large-v3-turbo | 8.7% | 4.6% | 4.6% | 11 / 237 |
| parakeet | 9.1% | 6.8% | 6.8% | 16 / 237 |
| qwen | 12.0% | 5.9% | 5.9% | 14 / 237 |

## Differences per clip (numbers normalised)

### Names, money and a date (`budget-names`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: raghunathan -> ragunathan
- qwen: raghunathan -> ragunathan; mateo -> matteo

### Technical terms, UK voice (`migration-acronyms`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: postgresql 16 -> postgres ql16
- qwen: none

### Amounts written as digits, Australian voice (`spend-numbers`)

- small: karen -> karin
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: none

### Acronyms, Irish voice (`compliance-irish`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: none
- qwen: none

### Places and a Wi-Fi name, Indian voice (`office-indian`)

- small: none
- large-v3: none
- large-v3-turbo: wi fi -> wifi; aanya -> anya
- parakeet: aanya -> anya
- qwen: none

### Vietnamese and Kenyan names, South African voice (`pricing-south-african`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: linh dmitri -> lin dimitri
- qwen: linh -> lin; kwame -> qua mei

### Action items, fast (`action-items-fast`)

- small: none
- large-v3: none
- large-v3-turbo: none
- parakeet: mei lin -> maylin
- qwen: roadmap -> road map

### Metrics and units, fast (`latency-fast`)

- small: p99 -> page 99
- large-v3: p99 -> page 99
- large-v3-turbo: 240 milliseconds -> 240ms; p99 -> page 99
- parakeet: p99 -> page 99
- qwen: p99 -> page 99

### Times, room and dial-in codes (`meeting-logistics`)

- small: bay b -> baby
- large-v3: bay b -> baby
- large-v3-turbo: bay b -> baby
- parakeet: bay b -> bb
- qwen: bay -> (nothing); in code -> encode

### Surnames and release gates, fast Indian voice (`release-gates-fast`)

- small: none
- large-v3: nguyen -> when
- large-v3-turbo: nguyen -> when; ffmpeg -> fmpeg
- parakeet: nguyen okonkwo -> when akonco; diarizer -> diorizer; ffmpeg -> feg
- qwen: nguyen -> when; ffmpeg -> peg
