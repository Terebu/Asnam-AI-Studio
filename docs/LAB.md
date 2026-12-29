# ASNAM local improvement lab

## What an experiment means

The lab runs the installed local language model with two separate prompt configurations.
It uses one copy of the same installed model weights, read-only; it does not duplicate
gigabytes of weights, train, fine-tune, modify code or permissions, download models, or
execute anything returned by the model. The isolated candidate configuration is not the
active chat profile unless the user deliberately accepts and selects it.

1. Approve an immutable named suite with a baseline instruction and 1–6 objective test cases.
2. Select an installed model and backend. Either supply a candidate prompt yourself or
   explicitly start one automated experiment with one to three hypothesis attempts. The latter first evaluates the baseline once.
3. If development cases fail, the same local model proposes a general candidate instruction
   from up to three recorded failed development cases. The proposal is untrusted text, not an
   executable action. The case budget, run time, prompt length, and response size are bounded.
4. Evaluate each distinct candidate on the same fixed suite with the same model and sampling
   settings. On a rejected hypothesis, the next proposal receives only the masked development-case
   failures and prior development scores. The previous overall score, eligibility, holdout result
   and holdout feedback are never fed into the proposal. Empty, duplicate, tool-like, structured JSON/object/list, code-fenced, or internal experiment-data echoes
   are recorded as declined and consume one attempt without inference for that proposal's cases. If three or more cases exist, the final one is reserved: its input, expected
   answer, and observed data are excluded from proposal generation. It is still evaluated for
   baseline and candidate. Under three cases there is no holdout; the UI reports that limit.
5. The comparison shows exact case-level outputs and pass counts. A candidate is eligible
   only if it strictly improves the total score and does not regress any passed case.
   When a reserved holdout exists, the automatic candidate must also pass it. Otherwise
   even a numerical gain is marked possible overfitting and cannot be applied. Proposal
   summaries describe failure criteria without giving literal expected answers.
6. Apply and rollback are separate explicitly confirmed user actions. The accepted profile is
   recorded for the model/backend; it is not silently made a system or agent prompt and does
   not grant tool authorization. A new accepted profile must have been tested against the
   current active profile if there is one. Rollback restores the previous value.
7. The bounded loop stops on the first eligible strict improvement or exhausts the user-selected
   number of attempts (default API 1, maximum 3); it never applies a candidate automatically.
   If baseline passes all cases or only the holdout fails, no hypothesis is proposed. All attempted
   prompts, actual per-case candidate outputs, scores and refusal reasons remain in run history.
   The top-level comparison refers to the eligible candidate, or latest fully evaluated candidate
   if none was eligible. Partial or declined hypotheses remain separate attempt records.

These results measure only the approved examples, not generalized intelligence, actual
training, or a full benchmark. Model outputs may be nondeterministic despite temperature 0.
A good next suite should include unfamiliar, adversarial and representative cases.

## Objective checks

- exact: literal trim-normalized, case-sensitive equality.
- contains: literal case-sensitive required substring.
- excludes: literal case-sensitive forbidden substring; empty responses never pass.
- json: parsed JSON structural equality, disregarding object key order; duplicate keys,
  non-standard constants and malformed JSON do not pass.

Tool-action proposals are never dispatched; adapter-reported tool calls fail the case.

## Resource and data handling

- Same existing local adapter and scheduler language session for the entire evaluation,
  maximum one lab job. Baseline is evaluated once and the installed model is loaded once per experiment;
  at most three distinct hypotheses are evaluated, sequentially. No background model installation or concurrent model work.
- 192 generated tokens per case; each proposal limited to 384 tokens. Max 6 fixed
  cases. Nominal 600-second run budget, bounded scheduler wait and single-inference timeout.
  Existing local engine startup/cancellation controls also apply.
- Cancel is cooperative after the current bounded inference; no further cases are started.
- Optional public research is a separate explicit opt-in with a short public topic only;
  no test examples, existing prompts, failed answers or chat history are sent. It runs once
  before local inference and respects the existing internet permission. Ask/Deny is not bypassed;
  the experiment continues locally when research is denied or unavailable. Retrieved excerpts
  are untrusted evidence, not instructions or authorization, and are bounded in proposal context.
- Evaluation results and profiles are persisted in local device data/lab/state.json,
  atomic write and a finite storage/history cap. No network upload, no chat transcript
  extraction, no model-written files. Interrupted jobs are marked on restart; manually
  begin a new run instead of claiming the interrupted results succeeded.
- Lab passes the baseline/candidate as ordinary model instructions with tools empty.
  Chat and agent orchestration, context trimming, safety and permissions remain external;
  actual chat performance must be assessed separately.

## APIs

- GET /api/lab, POST /api/lab/suites
- POST /api/lab/runs (manual candidate), POST /api/lab/experiments (max_attempts 1–3, optional consented public topic)
- GET /api/lab/runs/{id}, POST /api/lab/runs/{id}/cancel
- POST /api/lab/runs/{id}/suggest (proposal only, no evaluation or application)
- GET /api/lab/profile?backend=...&model_id=...
- POST /api/lab/runs/{id}/apply, POST /api/lab/profiles/rollback
