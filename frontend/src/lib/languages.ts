// Languages shown first, because they are the ones people pick most often here. The rest follow alphabetically.
const COMMON = ['en', 'vi', 'es', 'fr', 'de', 'ja', 'zh', 'ko']
// Whisper codes that browsers cannot name, or name differently from Whisper.
const NAMES: Record<string, string> = { zh: 'Chinese', yue: 'Cantonese', jw: 'Javanese', haw: 'Hawaiian', no: 'Norwegian', tl: 'Tagalog', my: 'Burmese' }

let display: Intl.DisplayNames | null = null
try { display = new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' }) } catch { /* very old browser: codes are shown */ }

export const AUTO: [string, string] = ['auto', 'Auto detect']
// NVIDIA Parakeet TDT 0.6B v3: Bulgarian through Ukrainian, as listed on the model card.
export const PARAKEET_EUROPEAN = new Set(['bg', 'hr', 'cs', 'da', 'nl', 'en', 'et', 'fi', 'fr', 'de', 'el', 'hu', 'it', 'lv', 'lt', 'mt', 'pl', 'pt', 'ro', 'sk', 'sl', 'es', 'sv', 'ru', 'uk'])

export function languageName(code: string): string {
  if (code === AUTO[0]) return AUTO[1]
  try { return NAMES[code] ?? display?.of(code) ?? code } catch { return code }
}

export const isLanguageCode = (code: string) => code === AUTO[0] || /^[a-z]{2,3}$/.test(code)

export function languageGroups(codes: string[] | undefined): { common: Array<[string, string]>; others: Array<[string, string]> } {
  const named = (list: string[]) => list.map(code => [code, languageName(code)] as [string, string])
  const known = codes?.length ? codes : COMMON
  return {
    common: named(COMMON.filter(code => known.includes(code))),
    others: named(known.filter(code => !COMMON.includes(code))).sort((a, b) => a[1].localeCompare(b[1])),
  }
}
