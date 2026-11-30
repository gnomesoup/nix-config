import { join } from "node:path";
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { createOrchestrator, projectSettings } from "./core.mjs";

const tool = "herdr_worker";
const stateDir = () => join(getAgentDir(), "herdr-orchestration-projects");
const availableHere = () => process.env.HERDR_ENV === "1" && Boolean(process.env.HERDR_PANE_ID);

function lookup(ctx: ExtensionContext, key: string) {
  const split = key.indexOf("/");
  if (split < 1 || split === key.length - 1) throw new Error("Use an exact provider/model-id.");
  const model = ctx.modelRegistry.find(key.slice(0, split), key.slice(split + 1));
  if (!model || !ctx.modelRegistry.hasConfiguredAuth(model)) {
    throw new Error(`Model ${key} is unknown or has no configured authentication.`);
  }
  return model;
}

export default function orchestration(pi: ExtensionAPI) {
  if (process.env.PI_HERDR_WORKER === "1") return;
  const settings = (ctx: ExtensionContext) => projectSettings(stateDir(), ctx.cwd);
  const workers = createOrchestrator(async (args: string[], options?: { signal?: AbortSignal; timeout?: number }) => {
    if (!availableHere()) throw new Error("Not inside a Herdr pane.");
    const response = await pi.exec("herdr", args, { timeout: 5000, ...options });
    // Herdr's read command returns raw text rather than a JSON envelope.
    if (response.code === 0 && args[0] === "agent" && args[1] === "read") return response.stdout;
    const data = (() => {
      try {
        return JSON.parse(response.code === 0 ? response.stdout : response.stderr);
      } catch {
        return null;
      }
    })();
    if (response.code !== 0 || !data?.result) {
      const code = data?.error?.code;
      const label = typeof code === "string" && /^[a-z_]+$/.test(code) ? code : "no verified response";
      throw Object.assign(new Error(`Herdr ${args[0]} ${args[1]}: ${label}`), { code: label });
    }
    return data.result;
  });

  function active(enable: boolean) {
    const current = pi.getActiveTools();
    if (enable && !current.includes(tool)) pi.setActiveTools([...current, tool]);
    if (!enable && current.includes(tool)) pi.setActiveTools(current.filter((name) => name !== tool));
  }

  async function sync(ctx: ExtensionContext) {
    try {
      active(availableHere() && (await settings(ctx).read()).enabled);
    } catch {
      active(false);
    }
  }

  const usage = "Usage: /orchestrate [on|off|toggle|status|model <provider>/<model-id>|model clear|cleanup]";
  pi.registerCommand("orchestrate", {
    description: "Set Herdr orchestration and the light model for this project",
    getArgumentCompletions: (prefix) => ["on", "off", "toggle", "status", "model", "model clear", "cleanup"]
      .filter((value) => value.startsWith(prefix)).map((value) => ({ value, label: value })),
    handler: async (args, ctx) => {
      try {
        const arg = args.trim();
        if (arg === "cleanup") {
          const result = await workers.cleanPending();
          ctx.ui.notify(result.join("\n") || "No pending worker panes in this session.", "info");
          return;
        }
        const store = settings(ctx);
        let value = await store.read();
        if (arg === "on" || arg === "off" || arg === "toggle") {
          value = await store.update({ enabled: arg === "on" || (arg === "toggle" && !value.enabled) });
        } else if (arg === "model clear") {
          value = await store.update({ model: undefined });
        } else if (arg.startsWith("model ")) {
          const key = arg.slice(6).trim();
          lookup(ctx, key);
          value = await store.update({ model: key });
        } else if (arg && arg !== "status" && arg !== "model") {
          ctx.ui.notify(usage, "warning");
          return;
        }
        active(value.enabled && availableHere());
        ctx.ui.notify(`Herdr orchestration ${value.enabled ? "on" : "off"} for this project. Light model: ${value.model ?? "not set"}.${availableHere() ? "" : " Worker launches require a Herdr pane."}`, "info");
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : "Orchestration settings failed.", "error");
      }
    },
  });

  async function closeout(ctx: ExtensionContext) {
    const leftovers = (await workers.cleanPending()).filter((line: string) => line.includes("left open:"));
    if (leftovers.length) ctx.ui.notify(leftovers.join("\n"), "warning");
  }

  pi.on("session_start", (_event, ctx) => sync(ctx));
  pi.on("before_agent_start", (_event, ctx) => sync(ctx));
  pi.on("agent_settled", (_event, ctx) => closeout(ctx));
  pi.on("session_shutdown", (_event, ctx) => closeout(ctx));
  pi.registerTool({
    name: tool,
    label: "Herdr worker",
    description: "Run one bounded Pi worker in Herdr, collect its evidence, and close its pane when safe.",
    defaultActive: false,
    promptGuidelines: ["When using herdr_worker, first load the herdr-orchestration skill. Do not use raw Herdr commands to bypass project off or managed cleanup."],
    parameters: Type.Object({
      task: Type.String({ minLength: 1, maxLength: 3500, description: "Goal, current artifacts, scope, and acceptance criteria." }),
      light: Type.Optional(Type.Boolean({ description: "Use the configured light model for straightforward work only." })),
      write: Type.Optional(Type.Boolean({ description: "Allow a bounded implementation, not a reviewer. Default read-only tools." })),
      keep: Type.Optional(Type.Boolean({ description: "Leave the pane open only if the user wants to keep using it." })),
    }),
    async execute(_callId, params, signal, _onUpdate, ctx) {
      const parent = process.env.HERDR_PANE_ID;
      if (!parent || !availableHere()) throw new Error("Not inside a Herdr pane.");
      const value = await settings(ctx).read();
      if (!value.enabled) throw new Error("Herdr orchestration is off for this project.");
      const model = params.light ? (value.model ? lookup(ctx, value.model) : undefined) : ctx.model;
      if (!model) throw new Error(params.light ? "No light worker model set; use /orchestrate model." : "No parent model available for the worker.");
      const report = await workers.run({
        parent,
        cwd: ctx.cwd,
        task: `Worker assignment:\n${params.task}`,
        model,
        readOnly: !params.write,
        keep: params.keep,
        signal,
      });
      return {
        content: [{ type: "text", text: `${report.ok ? "Worker report (unverified)" : "Worker failed"}: ${report.text}${report.pane ? `\nHerdr ${report.pane}: ${report.cleanup}` : ""}` }],
        details: { ok: report.ok, pane: report.pane, cleanup: report.cleanup },
        isError: !report.ok,
      };
    },
  });
}
