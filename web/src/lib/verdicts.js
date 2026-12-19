// Verdicts from the Verifier, with the badge each one shows.
export const VERDICTS = {
  supported: { mark: '✓', label: 'Supported', color: 'var(--color-v-supported)', hint: 'A quote in the sources backs the claim' },
  contradicted: { mark: '✗', label: 'Contradicted', color: 'var(--color-v-contradicted)', hint: 'A quote in the sources says something different' },
  mismatch: { mark: '⚠', label: 'Mismatch', color: 'var(--color-v-mismatch)', hint: 'Two sources disagree with each other' },
  not_enough_info: { mark: '?', label: 'No source', color: 'var(--color-v-nei)', hint: 'No source mentions it' },
  unverifiable: { mark: '—', label: 'Unverifiable', color: 'var(--color-v-unverifiable)', hint: 'The quote failed the quote check twice' },
}

export const AGENT_INFO = {
  scraper: { name: 'Scraper + Cleaner', station: 'gathers' },
  pitch: { name: 'Pitch agent', station: 'wraps' },
  verifier: { name: 'Verifier', station: 'checks' },
  tts: { name: 'Voice + extras', station: 'delivers' },
}

AGENT_INFO.persona = { name: 'Persona voter (bought)', station: 'votes' }
