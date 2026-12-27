# Submission Checklist

## Before publishing

- [ ] Put real Groq and Gemini keys in `.env` locally.
- [ ] Set a strong `ADMIN_API_KEY` and keep `.env` out of Git.
- [ ] Confirm `TOMATO_EVAL_HOOKS=true` for the evaluator deployment.
- [ ] Run `python -m pytest -q`.
- [ ] Verify `GET /api/eval/providers`.
- [ ] Create a team through `POST /api/eval/team` and save the returned key securely.
- [ ] Send a normal chat request and confirm a real provider responds.
- [ ] Send the same request with `X-Tomato-Chaos: fail-provider=groq`.
- [ ] Repeat with `fail-provider=gemini`.
- [ ] Test both streaming and function/tool calls.
- [ ] Test team RPM, token budget, INR budget and blocked-topic responses.
- [ ] Verify email, phone, Aadhaar-like and PAN-like values are redacted before provider requests.
- [ ] Test JSON Schema invalid output and repair retry.
- [ ] Create prompt v1 and v2, create an eval dataset, and run the two-provider comparison.
- [ ] Verify traces and dashboard metrics.
- [ ] Run `load_test.py` with 50 concurrent streams and record actual results.
- [ ] Test the refund agent with seeded mock order IDs `ORD-1001`, `ORD-1002`, and `ORD-1003`.
- [ ] Confirm `.env`, databases, `.venv`, and logs are absent from `git status`.

## Do not claim without evidence

- Do not claim the 50-stream overhead target is met until measured.
- Do not claim production durability for the in-process queue or SQLite storage.
- Do not claim exact INR billing until token prices and the USD/INR rate are set to verified values.
- Do not claim that the reference agent issues refunds; it only looks up mock orders and returns guidance.
