# Measure AI agent cost per successful task

Compare two agent variants on the same 24 synthetic cases. Aggregate billable events by task and divide by the cases that passed at the cutoff.

1. In GitHub, open this directory or clone the repository with `git clone --branch lab/ai-engineering-learning-lab --single-branch https://github.com/krpraveen0/ai-engineering.git`.
2. From the directory where you ran the clone command, change to `ai-engineering/production-ai-agents-on-aws/02-cost-per-success`.
3. Run the lab with Python 3.12. It needs no packages.

```bash
python3 -I -B -X dev agent_cost_lab.py
```

| Variant | Passed | Spend | Cost per pass |
| --- | ---: | ---: | ---: |
| Control | 22 of 24 | $0.120000 | $0.005455 |
| Candidate | 16 of 24 | $0.100000 | $0.006250 |

The script checks duplicate event delivery, a real billable retry in the fixture, conflicting usage, and zero successes. A test failure exits nonzero. On Windows, use `py -3.12` in place of `python3`.

All usage and outcome data in this lab are synthetic. See [the AWS Builder Center article](https://builder.aws.com/content/3NRtgQXz4kvz5Vze7FYwQ2ouqS3/how-to-measure-ai-agent-cost-on-aws-from-trace-to-successful-task) for guidance on reconciling AWS estimates and business outcomes.
