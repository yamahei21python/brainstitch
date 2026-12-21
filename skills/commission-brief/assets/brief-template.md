# Commission: <the actual question, in one sentence>

## Background (all figures below are measured; sources named per figure)
- <measured value> (source: <attached file / addendum n / "VM-only, quoted in this brief">)
- Attached: <file list with versions; state what the delegate can and cannot see>

## The question
<the refined question>

## Scope
<the in/out boundary — defined here only, nowhere else>
Out of scope: <known limitations etc.>

## Candidate approaches (consider all; alternatives, and the answer may be a composition)
1. <approach (or equivalent, hedged)> — mechanism / which failure signature it fixes or not and why /
   cost on <VM spec> / reachability with free/public RPCs (probe read-only where permitted; else UNCONFIRMED)
2. …

## Constraints
- <including the read-only clarification>
  e.g. Read-only RPC probes (eth_call, debug_traceTransaction, block/receipt fetches) are permitted
  and expected; "do not execute against mainnet" means do not broadcast transactions.

## Acceptance criteria
- <status match / metric within tolerance / log equality incl. pinned values>
- Out of scope: <l1Fee etc.>

## Failure signatures (measured)
- <target 1>: <exact description of the difference — which log, which word, both hex values>
- <target 2>: …

## Deliverable
- One markdown report `<name>.md` in the current working directory, in <language>
- Every tool-behaviour claim backed by an official source URL plus quoted line(s), pinned to <version>;
  unverifiable → UNCONFIRMED
- One recommended procedure per target, as concrete commands
- A small decisive experiment per recommendation (exact run + pass/fail against the acceptance criteria)
- If no candidate reaches the bar, say so plainly with best achievable fidelity and the blocking
  reason — do not force a recommendation
