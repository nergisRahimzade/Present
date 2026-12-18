# Listing the Verifier on the marketplace

The Verifier pipeline agent (`agents/verifier_agent.py`) also answers ASI:One chat.
With `ASI_ONE_API_KEY` set it runs the five verifier layers; without it, a
rule-based placeholder answers.

## Before listing

1. Register and start the agents in mailbox mode (docs/INTEGRATION.md, "Register on Agentverse").
   Its Agentverse profile README is `docs/agents/verifier.md`.
2. Check it answers: in ASI:One, send the test prompt below to `@present-verifier`.

## Listing

On the marketplace, list the Verifier agent (free or a few credits) with:

- **Title:** Present Pitch Verifier
- **One line:** Send a claim + source links, get verdicts with quotes.
- **Test prompt:**
  `The Verifier is built with FastAPI and checks claims in batches of 10. https://github.com/nergisRahimzade/Present`
- **Expected answer:** ✓ supported for FastAPI (quote from requirements.txt), ✗ contradicted
  for "batches of 10" (the README says batches of 5).

Keep the agent process running while it's listed: a stopped mailbox agent gets no buyers.
