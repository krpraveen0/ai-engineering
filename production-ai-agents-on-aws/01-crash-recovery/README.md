# Recover an agent after a crash

A ticket service commits a write before a workflow can save its receipt. Compare replay with a plain write and replay with a stable action ID.

1. In GitHub, open this directory or clone the repository with `git clone --branch lab/ai-engineering-learning-lab --single-branch https://github.com/krpraveen0/ai-engineering.git`.
2. From the directory where you ran the clone command, change to `ai-engineering/production-ai-agents-on-aws/01-crash-recovery`.
3. Run the lab with Python 3.12. It needs no packages.

```bash
python3 -I -B -X dev resume_agent.py
```

| Scenario | Tickets after the retry |
| --- | ---: |
| Crash after write, no deduplication | 2 |
| Crash after write, sink deduplicates | 1 |
| Crash before write, sink deduplicates | 1 |
| Approval missing | 0 |

The script also checks that a repeated action ID with a changed payload is rejected. A test failure exits nonzero. On Windows, use `py -3.12` in place of `python3`.

The two temporary SQLite stores model independent commits. The local run exercises the failure boundary and the deduplication contract described in [the AWS Builder Center article](https://builder.aws.com/content/3NQBTMb2tlI0aJkMLdDqdDhzlwf/how-to-build-an-ai-agent-that-can-resume-after-a-crash).
