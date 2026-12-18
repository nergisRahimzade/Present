"""Layer 4: code checks that can override the judge.

- Quote check: rapidfuzz partial ratio >= 90, one retry, then unverifiable.
- Number check: regex numbers in claim and quote must match.
- README vs code: tech claims checked against package.json,
  requirements.txt, pyproject.toml.
- Cross-source conflicts: different values for the same fact -> mismatch.
"""
