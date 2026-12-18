# Present Pitch Verifier

Checks each claim in a pitch against the project's own sources. Every verdict (supported, contradicted, mismatch, not enough info, unverifiable) comes with the exact source quote behind it, and code checks that the quote really exists in the source. Returns a groundedness score.

Part of **Present**, the verified pitch generator: Scraper -> Pitch Writer -> Pitch Verifier -> Voice.
