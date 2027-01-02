// Loads one of jocal's Pi extensions the way Pi does (its default export gets the ExtensionAPI), then runs a tool
// it registered once. Usage: node pi_tool.mjs <extension> <tool name> <cwd> '<params json>'
// Prints {"name", "text", "details"} for a result, or {"name", "error"} when execute throws (Pi's failed tool result).
// With <tool name> `--calls`, the params are a list of [tool name, params] run in order in one process (as in one Pi
// session, so state like web_search's source ids carries over), and a list of those objects is printed.
// PI_TOOL_ABORT_MS=<ms> cancels each call after that long, as Pi does when the user interrupts.
const [extension, name, cwd, params] = process.argv.slice(2);
const tools = [];
const pi = { registerTool: (tool) => tools.push(tool) };
await (await import(extension)).default(pi);

async function run(toolName, toolParams) {
  const tool = tools.find((t) => t.name === toolName);
  try {
    const abort = process.env.PI_TOOL_ABORT_MS ? AbortSignal.timeout(Number(process.env.PI_TOOL_ABORT_MS)) : undefined;
    const result = await tool.execute("call-1", toolParams, abort, undefined, { cwd });
    return { name: tool.name, text: result.content.map((c) => c.text).join(""), details: result.details ?? null };
  } catch (e) {
    return { name: tool.name, error: e.message };
  }
}

if (name === "--calls") {
  const out = [];
  for (const [toolName, toolParams] of JSON.parse(params)) out.push(await run(toolName, toolParams));
  console.log(JSON.stringify(out));
} else {
  console.log(JSON.stringify(await run(name, JSON.parse(params))));
}
