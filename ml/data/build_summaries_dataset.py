from __future__ import annotations

import json
from pathlib import Path

# Small summarization dataset (input note -> target summary).
# For real quality, grow this with human-written summaries from real notes.

ROWS = [
    {"id": "sum-001", "text": "Meeting notes: discussed Q2 roadmap, owners assigned, follow up next Tuesday. John will prepare demo, Sara will update docs.", "summary": "Team discussed Q2 roadmap, assigned owners, and set follow-ups for demo and docs."},
    {"id": "sum-002", "text": "Standup sync: backend finished API, frontend blocked on CORS, QA starts tomorrow. I will fix login bug and review PRs today.", "summary": "Backend API is done, frontend is blocked by CORS, and QA starts tomorrow."},
    {"id": "sum-003", "text": "Customer reported login error 500 when submitting the form. Error in worker logs shows timeout while calling model service. Need to troubleshoot urgently.", "summary": "Customer hit a 500 login error likely related to model service timeout; needs urgent troubleshooting."},
    {"id": "sum-004", "text": "Bug: notes page crashes when summary is missing. Frontend console shows TypeError cannot read properties of undefined reading length.", "summary": "Notes page crashes when summary is missing due to an undefined field in the UI."},
    {"id": "sum-005", "text": "Plan next sprint: finish model service and start RAG milestone. Set deadline for fine-tuning experiment and metrics report.", "summary": "Next sprint will finish the model service, start RAG, and set deadlines for fine-tuning and metrics."},
    {"id": "sum-006", "text": "Roadmap for Q3 includes agent workflow and TTS demo. Goal is to learn ML, NLP, LLM, and agents in one project.", "summary": "Q3 roadmap includes an agent workflow and TTS demo to cover ML, NLP, LLM, and agents."},
    {"id": "sum-007", "text": "Remember to buy groceries after work. Buy milk, eggs, and bread. Also call mom this evening.", "summary": "Buy groceries including milk, eggs, and bread, then call mom in the evening."},
    {"id": "sum-008", "text": "Book dentist appointment for next week. Need to pay electricity bill before Friday and pick up dry cleaning tomorrow morning.", "summary": "Book a dentist appointment, pay the electricity bill before Friday, and pick up dry cleaning tomorrow."},
    {"id": "sum-009", "text": "The weather is nice today. I read an interesting article about software design and saved a link to a Kafka tutorial.", "summary": "A general note about nice weather, a software design article, and a saved Kafka tutorial."},
    {"id": "sum-010", "text": "Just testing the PulseAI app. The worker processed the note successfully and the API feels fast after caching.", "summary": "PulseAI test note confirming the worker processed successfully and API is faster with caching."},
    {"id": "sum-011", "text": "Project kickoff meeting with timeline, roles, and responsibilities. Engineering will handle backend and worker, frontend team owns UI, and DevOps owns deployment checklist.", "summary": "Kickoff meeting defined timeline, roles, and ownership across backend, frontend, and DevOps."},
    {"id": "sum-012", "text": "Support ticket: user cannot reset password, email not arriving. Investigate SMTP configuration and check spam filters. Customer is blocked from account access.", "summary": "User cannot reset password because reset email is not arriving; investigate SMTP and spam filtering."},
    {"id": "sum-013", "text": "Plan to add retry jitter and monitor failure rates. Also fix Redpanda healthcheck and run Kafka smoke test.", "summary": "Plan includes adding retry jitter, monitoring failures, fixing Redpanda healthcheck, and testing Kafka."},
    {"id": "sum-014", "text": "Call transcript summary: action items assigned to each owner. Maria will draft proposal, Alex will review security, and team will reconvene Friday.", "summary": "Call assigned action items to Maria, Alex, and the team, with a follow-up on Friday."},
    {"id": "sum-015", "text": "Investigate why Redis cache is not invalidating after create. Notes list shows stale data until manual refresh. Need to review cache versioning logic.", "summary": "Redis cache is not invalidating after note creation, causing stale notes until refresh."},
    {"id": "sum-016", "text": "Personal goal: read 20 pages tonight, practice guitar for 30 minutes, and take a walk after lunch.", "summary": "Personal goals are to read, practice guitar, and take a walk today."},
    {"id": "sum-017", "text": "Weekly leadership meeting discussed hiring plan and budget. Decision: hire one backend engineer and one ML engineer next quarter.", "summary": "Leadership approved hiring one backend engineer and one ML engineer next quarter."},
    {"id": "sum-018", "text": "Need to plan database migration for pgvector support. Local Postgres lacks pgvector extension so we must use Docker pgvector image or cloud Postgres.", "summary": "Plan pgvector migration; local Postgres lacks the extension so use Docker or cloud Postgres."},
    {"id": "sum-019", "text": "Incident: worker crashed after malformed event payload. Add payload validation, dead-letter handling, and alerting for repeated failures.", "summary": "Worker crashed on malformed event payload; add validation, DLQ handling, and alerts."},
    {"id": "sum-020", "text": "General note: keep commits small, write tests, and document decisions. This helps portfolio projects look professional.", "summary": "Reminder to keep commits small, test changes, and document decisions."},
    {"id": "sum-021", "text": "Meeting with marketing to align launch messaging and dates. Launch is planned for May 10 and marketing needs screenshots by May 3.", "summary": "Marketing aligned on a May 10 launch and needs screenshots by May 3."},
    {"id": "sum-022", "text": "User reported incorrect category on support emails. We need better training data and evaluation for the classifier.", "summary": "Classifier mislabeled support emails; improve training data and evaluation."},
    {"id": "sum-023", "text": "Plan to document architecture decisions in docs folder. Include event flow, idempotency, caching, and model versioning.", "summary": "Document architecture decisions covering event flow, idempotency, caching, and model versioning."},
    {"id": "sum-024", "text": "Doctor appointment at 3pm Thursday. Set alarm and remember to bring insurance card.", "summary": "Doctor appointment is Thursday at 3pm; bring insurance card and set an alarm."},
    {"id": "sum-025", "text": "RAG milestone plan: add pgvector, chunk notes, create embeddings, retrieve top matches, and ground LLM answers with citations.", "summary": "RAG plan is to add pgvector, embed note chunks, retrieve relevant context, and return grounded LLM answers."},
    {"id": "sum-026", "text": "Agent milestone plan: build LangGraph tool-using assistant that can search notes and answer questions safely. Tools must be allowlisted and outputs validated.", "summary": "Agent plan is a safe LangGraph assistant with allowlisted tools and validated outputs."},
    {"id": "sum-027", "text": "Bug report: duplicate notes appear after retry. Root cause may be missing idempotency key handling in frontend retry logic.", "summary": "Duplicate notes appear after retries, likely due to missing idempotency handling."},
    {"id": "sum-028", "text": "Retrospective meeting: what went well, what to improve, action owners. Team liked fast delivery but wants better test coverage.", "summary": "Retrospective noted fast delivery and assigned actions to improve test coverage."},
    {"id": "sum-029", "text": "Need to buy dog food and treats, then schedule vet visit next month.", "summary": "Buy dog supplies and schedule a vet visit next month."},
    {"id": "sum-030", "text": "The model service response looks good. Next step is to add evaluation metrics and compare baseline with fine-tuned model.", "summary": "Model service works; next step is evaluation metrics and baseline versus fine-tuned comparison."},
]


def main() -> None:
    out = Path("ml/data/summaries_labeled.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ROWS) + "\n", encoding="utf-8")
    print(f"wrote {len(ROWS)} rows to {out}")


if __name__ == "__main__":
    main()
