// The harness's hooks for a pi lane, in pi's own event model.
//
// The other lanes register their guard as a settings-file hook: Claude Code reads
// `PreToolUse` from `.claude/settings.json`, the Copilot CLI `preToolUse` from
// `$COPILOT_HOME/settings.json`. pi has no such file -- its seam is an EXTENSION, loaded
// with `-e <file>`: `tool_call` can block a call outright, `tool_result` can rewrite the
// result before the model sees it. Those two are exactly the two things this harness needs,
// and they are wired here as RELAYS to the same stdlib scripts the other lanes run, so
// "what counts as reading the answer key" and "what Code Memory answers" stay one definition
// each rather than forking per agent.
//
// Two environment knobs, both set by `PiWebBenchRunner._segment`:
//   TE_PI_NET_GUARD          absolute path to te_harness/guards/net_guard.py
//   TE_PI_NET_GUARD_LOG      the row's block log (net_guard appends one line per refusal)
//   TE_PI_CODE_MEMORY          absolute path to te_harness/guards/code_memory_hook.py
//   TE_PI_CODE_MEMORY_SOCKET   the driver's channel socket for this task
//
// Failure policy is the same as the scripts' own: a relay that cannot run answers NOTHING
// rather than failing the agent. A blocked call is the only thing that changes behaviour,
// and it only happens on an explicit exit status 2 from the guard.
import { spawnSync } from "node:child_process";

function relay(script, args, payload) {
  const python = process.env.TE_PI_PYTHON || "python3";
  try {
    return spawnSync(python, [script, ...args], {
      input: JSON.stringify(payload),
      encoding: "utf8",
      env: process.env,
      timeout: 20000,
    });
  } catch (error) {
    return { status: -1, stdout: "", stderr: String(error) };
  }
}

export default function teHooks(pi) {
  const guard = process.env.TE_PI_NET_GUARD;
  if (guard) {
    pi.on("tool_call", async (event) => {
      // Only the shell can name an answer key: `read`/`write`/`edit` reach the workspace,
      // and pi's web tools are not loaded on this lane.
      if (event.toolName !== "bash") return;
      const out = relay(guard, [], {
        tool_name: "bash",
        tool_input: event.input || {},
      });
      if (out.status === 2) {
        const reason = (out.stderr || "").trim() || "blocked by the harness's net guard";
        return { block: true, reason };
      }
      return;
    });
  }

  const code_memory = process.env.TE_PI_CODE_MEMORY;
  const socket = process.env.TE_PI_CODE_MEMORY_SOCKET;
  if (code_memory && socket) {
    pi.on("tool_result", async (event) => {
      // The call's own identity and outcome travel with it: a `read`'s capture is pinned to
      // the call that made it (`tool_use_id`) and a failed one proves nothing (`isError`).
      // Both are the fields pi's own extension sends the plugin (`plugin/pi`), so the
      // harness's relay carries the payload shape the Code Memory code already reads.
      const out = relay(code_memory, [socket], {
        tool_name: event.toolName,
        tool_use_id: event.toolCallId,
        tool_input: event.input || {},
        tool_response: { content: event.content, isError: event.isError === true },
      });
      let text = "";
      try {
        const answer = JSON.parse((out.stdout || "").trim() || "{}");
        text = typeof answer.additionalContext === "string" ? answer.additionalContext : "";
      } catch (_error) {
        return;                      // an unreadable answer delivers nothing, never an error
      }
      if (!text) return;
      // Appended AFTER the result, which is where the other two lanes deliver it too. The
      // structured content is kept: dropping it would silently change what the agent sees
      // for tools whose result has machine-readable parts.
      const content = Array.isArray(event.content)
        ? event.content.concat([{ type: "text", text }])
        : [{ type: "text", text: String(event.content ?? "") + "\n" + text }];
      return { content };
    });
  }
}
