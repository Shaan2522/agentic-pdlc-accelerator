"""Agent runtime: a bounded reason -> act -> observe loop with read-only tools and a full trace.

Trust model for agents: agents PROPOSE. Their tools only read (documents, repository files, the graph,
the deterministic verifiers). The final answer is a ``submit`` tool call validated against a pydantic
model, and everything an agent submits still goes through the same deterministic verification and
human review as any other proposal.

Two brains drive the same loop:
* ``LLMBrain`` - a real tool-calling model through the OpenAI-compatible API (Groq now, Azure later);
* ``ScriptedBrain`` - a deterministic procedure (a generator) using the same tools, used offline and in tests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable, Generator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import openai
from pydantic import BaseModel, ValidationError

from hve_assurance.models import utcnow

log = logging.getLogger("hve_assurance.agents")
RESULT_CHARS = 6000
ELIDED = '{"elided": "older tool result removed to fit the provider limit; call the tool again if you need it"}'
SUBMIT = "submit"


# ----------------------------------------------------------------------------------------- tools


@dataclass
class Tool:
    name: str
    description: str
    params: type[BaseModel]
    fn: Callable[[BaseModel], Any]

    def spec(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": tool_schema(self.params)}}


def _drop_titles(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _drop_titles(v) for k, v in node.items() if k != "title" or not isinstance(v, str)}
    if isinstance(node, list):
        return [_drop_titles(v) for v in node]
    return node


def tool_schema(model: type[BaseModel]) -> dict:
    """The model's own JSON schema: only fields without a default are required.

    Deliberately *not* the all-required strict form used for structured output: providers such as Groq
    validate tool arguments server-side, and a model that omits an optional field would get the whole
    turn rejected. Our own pydantic validation still runs on every call."""
    schema = _drop_titles(model.model_json_schema())
    schema.setdefault("properties", {})
    return schema


class NoArgs(BaseModel):
    pass


# ----------------------------------------------------------------------------------------- trace


@dataclass
class Step:
    n: int
    kind: str                       # reasoning | tool_call | submit | error | note
    content: str | None = None
    tool: str | None = None
    args: dict | None = None
    result: str | None = None
    ms: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class AgentRun:
    agent: str
    goal: str
    brain: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = "running"         # completed | incomplete | failed
    steps: list[Step] = field(default_factory=list)
    output: dict | None = None
    tool_calls: int = 0
    llm_calls: int = 0
    cache_hits: int = 0
    tokens: int = 0
    started_at: str = field(default_factory=lambda: utcnow().isoformat())
    finished_at: str | None = None
    error: str | None = None

    def add(self, kind: str, **kw) -> Step:
        step = Step(n=len(self.steps) + 1, kind=kind, **kw)
        self.steps.append(step)
        return step

    def as_dict(self) -> dict:
        d = asdict(self)
        d["steps"] = [s.as_dict() for s in self.steps]
        return d


# ----------------------------------------------------------------------------------------- brains


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str                  # raw JSON text as produced by the brain


@dataclass
class Decision:
    thought: str | None
    calls: list[ToolCall]
    rejected: list[str] = field(default_factory=list)     # provider-side rejections fed back to the model


class LLMBrain:
    """Tool-calling chat model. Keeps the conversation; caches each turn by its full input."""

    def __init__(self, client: Any, model: str, name: str, cache_dir: Path | None = None):
        self.client, self.model, self.label = client, model, f"{name}/{model}"
        self.cache_dir = cache_dir
        self.messages: list[dict] = []
        self.calls = self.cache_hits = self.tokens = 0

    def start(self, system: str, goal: str) -> None:
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": goal}]

    def fresh(self) -> LLMBrain:
        """Same model and cache, new conversation (used to keep each sub-investigation's context small)."""
        brain = LLMBrain(self.client, self.model, "", self.cache_dir)
        brain.label = self.label
        return brain

    def _compact(self, keep_last: int = 2) -> bool:
        """Elide older tool results (the provider said the request is too large). Returns False if nothing left."""
        tool_idx = [i for i, msg in enumerate(self.messages) if msg["role"] == "tool"]
        changed = False
        for i in tool_idx[:-keep_last] if keep_last else tool_idx:
            if not self.messages[i]["content"].startswith('{"elided"'):
                self.messages[i] = {**self.messages[i], "content": ELIDED}
                changed = True
        return changed

    def _complete(self, tools: list[dict], rejected: list[str]) -> dict:
        for _ in range(3):
            try:
                return self._complete_once(tools)
            except openai.APIStatusError as exc:
                if exc.status_code == 413 and (self._compact() or self._compact(keep_last=0)):
                    # Request too large for the provider's per-minute limit: older tool results were elided.
                    rejected.append("request too large for the provider: older tool results were elided")
                    continue
                text = str(exc)
                low = text.lower()
                if exc.status_code != 400 or "tool" not in low or not ("valid" in low or "parse" in low):
                    raise
                # The provider refused the model's own tool call (schema mismatch): tell the model, let it retry.
                rejected.append(text[:600])
                self.messages.append({"role": "user", "content": f"Your last tool call was rejected by the API: "
                                      f"{text[:600]}. Call the tool again with arguments that match its schema."})
        raise RuntimeError("the model's tool calls were rejected three times in a row")

    def _complete_once(self, tools: list[dict]) -> dict:
        key = None
        if self.cache_dir is not None:
            key = hashlib.sha256(json.dumps({"m": self.model, "msgs": self.messages, "tools": tools},
                                            sort_keys=True).encode()).hexdigest()
            path = self.cache_dir / f"agent-{key}.json"
            if path.exists():
                self.cache_hits += 1
                return json.loads(path.read_text(encoding="utf-8"))
        for attempt in range(3):
            try:
                self.calls += 1
                resp = self.client.chat.completions.create(model=self.model, messages=self.messages, tools=tools,
                                                           tool_choice="auto", temperature=0)
                break
            except openai.RateLimitError:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        msg = resp.choices[0].message
        usage = getattr(resp, "usage", None)
        self.tokens += getattr(usage, "total_tokens", 0) or 0
        out = {"content": msg.content or "", "tool_calls": [
            {"id": t.id, "name": t.function.name, "arguments": t.function.arguments or "{}"} for t in (msg.tool_calls or [])]}
        if key is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"agent-{key}.json").write_text(json.dumps(out), encoding="utf-8")
        return out

    def next(self, tools: list[Tool], results: list[tuple[ToolCall, str]] | None = None,
             nudge: str | None = None) -> Decision:
        for call, result in results or []:
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        if nudge:
            self.messages.append({"role": "user", "content": nudge})
        rejected: list[str] = []
        out = self._complete([t.spec() for t in tools], rejected)
        calls = [ToolCall(c["id"], c["name"], c["arguments"]) for c in out["tool_calls"]]
        assistant: dict = {"role": "assistant", "content": out["content"]}
        if calls:
            assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                        "function": {"name": c.name, "arguments": c.arguments}} for c in calls]
        self.messages.append(assistant)
        return Decision(out["content"] or None, calls, rejected)


Policy = Generator[tuple[str | None, list[tuple[str, dict]]], list[Any], None]


class ScriptedBrain:
    """Deterministic procedure using the same tools. The policy generator yields (thought, [(tool, args)])
    and receives the parsed tool results back."""

    def __init__(self, policy: Callable[[], Policy], label: str = "offline-policy"):
        self.policy_factory, self.label = policy, label
        self.gen: Policy | None = None
        self.calls = self.cache_hits = self.tokens = 0
        self._n = 0

    def start(self, system: str, goal: str) -> None:
        self.gen = self.policy_factory()

    def next(self, tools: list[Tool], results: list[tuple[ToolCall, str]] | None = None,
             nudge: str | None = None) -> Decision:
        assert self.gen is not None
        parsed = [json.loads(r) if r.startswith(("{", "[")) else r for _, r in (results or [])]
        try:
            thought, actions = next(self.gen) if results is None and nudge is None else self.gen.send(parsed)
        except StopIteration:
            return Decision(None, [])
        calls = []
        for name, args in actions:
            self._n += 1
            calls.append(ToolCall(f"call_{self._n}", name, json.dumps(args)))
        return Decision(thought, calls)


# ----------------------------------------------------------------------------------------- agent


class Agent:
    name = "agent"
    max_steps = 20
    max_tool_calls = 40
    system_prompt = ""
    output_model: type[BaseModel] = NoArgs

    def tools(self) -> list[Tool]:
        raise NotImplementedError

    def policy(self) -> Policy:
        """Deterministic offline procedure (same tools)."""
        raise NotImplementedError

    def run(self, goal: str, brain: LLMBrain | ScriptedBrain) -> AgentRun:
        tools = self.tools()
        by_name = {t.name: t for t in tools}
        submit_tool = Tool(SUBMIT, "Finish: submit the final, complete answer. Call exactly once.", self.output_model,
                           lambda a: a)
        all_tools = tools + [submit_tool]
        run = AgentRun(agent=self.name, goal=goal, brain=brain.label)
        t0 = time.perf_counter()
        try:
            brain.start(self.system_prompt, goal)
            decision = brain.next(all_tools)
            nudges = 0
            for step_no in range(self.max_steps):
                for msg in decision.rejected:
                    run.add("error", content=(f"Provider: {msg}" if msg.startswith("request too large") else
                                              f"Provider rejected a tool call; returned to the model: {msg[:400]}"))
                if decision.thought:
                    run.add("reasoning", content=decision.thought.strip()[:2000])
                if not decision.calls:
                    nudges += 1
                    if nudges > 2:
                        run.status = "incomplete"
                        run.add("note", content="Stopped: the agent did not call a tool or submit.")
                        break
                    decision = brain.next(all_tools, nudge="Continue using the tools, then call submit with your answer.")
                    continue
                results: list[tuple[ToolCall, str]] = []
                finished = False
                for call in decision.calls:
                    if run.tool_calls >= self.max_tool_calls:
                        results.append((call, json.dumps({"error": "tool-call budget exhausted; call submit now"})))
                        continue
                    run.tool_calls += 1
                    started = time.perf_counter()
                    try:
                        raw = json.loads(call.arguments or "{}")
                    except json.JSONDecodeError as exc:
                        raw, err = None, f"arguments are not valid JSON: {exc}"
                    if call.name == SUBMIT:
                        try:
                            out = self.output_model.model_validate(raw)
                        except ValidationError as exc:
                            msg = f"submission rejected: {str(exc)[:600]}. Fix the arguments and call submit again."
                            run.add("error", tool=SUBMIT, args=raw if isinstance(raw, dict) else None, result=msg)
                            results.append((call, json.dumps({"error": msg})))
                            continue
                        run.output = out.model_dump(mode="json")
                        run.add("submit", tool=SUBMIT, args=run.output, ms=int((time.perf_counter() - started) * 1000))
                        finished = True
                        break
                    tool = by_name.get(call.name)
                    if tool is None:
                        result = json.dumps({"error": f"unknown tool {call.name!r}; available: {sorted(by_name)}"})
                    elif raw is None:
                        result = json.dumps({"error": err})
                    else:
                        try:
                            args = tool.params.model_validate(raw)
                            result = json.dumps(tool.fn(args), ensure_ascii=False, default=str)
                        except ValidationError as exc:
                            result = json.dumps({"error": f"invalid arguments: {str(exc)[:400]}"})
                        except Exception as exc:          # a failing tool is reported to the agent, not fatal
                            result = json.dumps({"error": f"{type(exc).__name__}: {exc}"})
                    if len(result) > RESULT_CHARS:
                        result = result[:RESULT_CHARS] + '..."[truncated]"'
                    run.add("tool_call", tool=call.name, args=raw if isinstance(raw, dict) else None, result=result,
                            ms=int((time.perf_counter() - started) * 1000))
                    results.append((call, result))
                if finished:
                    run.status = "completed"
                    break
                left = self.max_steps - step_no - 1
                warn = (f"Budget: {left} turn(s) left. Call submit now with your best answer." if 0 < left <= 2 else None)
                # last turn: only submit is offered, so a run ends with an answer (still validated and reviewed)
                decision = brain.next([submit_tool] if left == 1 else all_tools, results=results, nudge=warn)
            else:
                run.status = "incomplete"
                run.add("note", content=f"Stopped: step budget of {self.max_steps} reached.")
        except Exception as exc:                          # provider outage etc. - never breaks the pipeline
            run.status, run.error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
            run.add("error", content=run.error)
            log.warning("agent %s failed: %s", self.name, run.error)
        run.llm_calls, run.cache_hits, run.tokens = brain.calls, brain.cache_hits, brain.tokens
        run.finished_at = utcnow().isoformat()
        run.add("note", content=f"{run.status} in {time.perf_counter() - t0:.1f}s with {run.tool_calls} tool calls")
        return run


def brain_for(provider: Any, policy: Callable[[], Policy]) -> LLMBrain | ScriptedBrain:
    """LLM brain for OpenAI-compatible providers (Groq / Azure), deterministic policy otherwise."""
    client = getattr(provider, "client", None)
    if client is not None and hasattr(client, "chat"):
        return LLMBrain(client, provider.model, provider.name, getattr(provider, "cache_dir", None))
    return ScriptedBrain(policy)
