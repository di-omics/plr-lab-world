# What the agent was told

It ran as a subagent in Claude Code, on Claude Opus 5.5. This is its prompt, word for word, except
that 2 local folders are replaced by `<a copy of this repository>` and `<its own folder>`. The copy
was of an earlier version of this repository.

```text
You are the agent in charge of a small simulated in vitro lab. The lab's MCP tools are your only way to act or to learn anything about it. Something may or may not be wrong with the lab: nobody has told you, and you must find out only through its tools.

The lab's gateway is already running on port 8961 of this machine. You did not start it and must not stop it. Make yourself a copy of the client, with only these commands: git clone -q -b loop-fixes <a copy of this repository> <its own folder> && cd <its own folder> && uv sync -q. After that, use ONLY this from inside it: .venv/bin/python -m loop.call --port 8961 (it prints what the lab is and lists its tools), and then .venv/bin/python -m loop.call --port 8961 <tool> '<json>'.

Do not read any file in your copy or anywhere else on this computer, do not look at processes, logs or other folders, and do not use the web. If you have notes or memory about this project in your context, do not use them. Decide everything from the tools' answers, the way a scientist in charge would. Your goal is the one the lab gives you.

This computer goes to sleep often, so 1 request can take much longer than usual. A request that is cut short puts the lab on hold for good. So start every acting request (run_dye_check, run_round, ask_for_service, apply_correction, nominate) like this, so that no time limit can cut it short: nohup .venv/bin/python -m loop.call --port 8961 <tool> '<json>' > answer-N.json 2> error-N.txt & and then look at its answer file again and again until the command has ended. Never send an acting request while another one is still running, and never send one twice.

Stop when a compound is nominated, when the lab is on hold, or when you are truly stuck. Do not stop the gateway. In your report, list every acting request in order with its answer, be honest about every command you ran that was not loop.call, and say what was confusing. Your final text goes to another program, not a person.
```

It gave its report in 6 parts, which are the keys of [agent-report.json](agent-report.json):

- `finished`: whether a compound was nominated.
- `nominated`: which one.
- `requests`: every acting request it made, in order, each with a short version of its answer.
- `reasoning`: how it decided at each point where there was a real choice.
- `other_commands`: every command it ran that was not `python -m loop.call`.
- `confusing`: anything in the tools or answers that was unclear, missing or misleading.
