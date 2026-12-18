![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

# Present Pitch Verifier

Fact-checks claims about a software project against the project's own sources. Send a claim and up to 3 links (a GitHub repo, a demo site, a doc). Every verdict comes with the exact quote from the source behind it, and code checks that the quote really exists in the source. Tech claims are also checked against the repo's dependency files, not only its README.

## Try it

> The app is built with FastAPI and supports 12 languages. https://github.com/you/your-repo

The verifier splits the message into separate claims and answers each one:

```
✓ supported: The app is built with FastAPI
> fastapi
Source: https://github.com/you/your-repo/blob/main/requirements.txt
✗ contradicted: The app supports 12 languages
> Transcription supports 8 languages.
Source: https://github.com/you/your-repo/blob/main/README.md
```

## Verdicts

| Verdict | Badge | Meaning |
|---|---|---|
| supported | ✓ | A quote in the sources backs the claim |
| contradicted | ✗ | A quote in the sources says something different |
| mismatch | ⚠ | The README says it, but the dependency files don't |
| not enough info | ? | No source mentions it |
| unverifiable | — | No real quote could be found for it |

## How it works

1. Splits the message into atomic claims.
2. Finds the 3 best passages for each claim (keyword search plus embeddings).
3. An LLM judge must quote the passage it relies on.
4. Code rejects quotes that aren't in the source, numbers that don't match, and tech claims the dependency files contradict.

Part of **Present**, the verified pitch generator: Scraper -> Pitch Writer -> Pitch Verifier -> Voice.
