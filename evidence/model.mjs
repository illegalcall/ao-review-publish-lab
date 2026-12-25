// Local Anthropic Messages API for the labs. What it does depends on a LAB-* word in the prompt.
// Usage: node model.mjs <port> <request log> <recover flag file>
import { createServer } from "node:http";
import { appendFileSync, existsSync, readFileSync } from "node:fs";

const [port, log, recoverFlag] = process.argv.slice(2);
const textOf = (c) => (typeof c === "string" ? c : (c ?? []).map((b) => b.text ?? (b.type === "tool_result" ? textOf(b.content) : "")).join("\n"));
const note = (entry) => appendFileSync(log, `${JSON.stringify({ at: new Date().toISOString(), ...entry })}\n`);
const reset = new Date(Date.now() + 3 * 3600e3);
const pad = (n) => String(n).padStart(2, "0");
const resetText = `${reset.getFullYear()}-${pad(reset.getMonth() + 1)}-${pad(reset.getDate())} ${pad(reset.getHours())}:${pad(reset.getMinutes())}:${pad(reset.getSeconds())}`;
const limits = {
	"LAB-1308": `[1308][Usage limit reached for 5 hour. Your limit will reset at ${resetText}]`,
	"LAB-1302": "[1302][Rate limit reached for requests]",
};
const tools = {
	"LAB-TOOL": { command: "sleep 1500", timeout: 1800000, description: "Run a long build" },
	"LAB-REPORT": { command: "ao report --done --note 'Fixed the login redirect. Tests pass.'", description: "Report to the orchestrator" },
};

// LAB_REVIEWER=submit: play a reviewer that sends only the submit command its task file gives it.
// LAB_REVIEWER=anchors: the same with one comment on a deleted line and one on a quoted path (lab PR 17).
const reviewer = process.env.LAB_REVIEWER;
const anchors = " --comment-path calc.py --comment-line LEFT:3 --comment-body '[P2] The old divisor was right.' --comment-path 'src/[id]/my page.py' --comment-line 2 --comment-body '[P3] This returns the id, not a page.'";
const submitCommand = (all) => {
	const task = readFileSync([...all.matchAll(/`([^`]+\/task\.md)`/g)].at(-1)[1], "utf8");
	const session = /owned by worker session (\S+?)\./.exec(task)[1];
	const run = /, run ([0-9a-f-]{36})\)/.exec(task)[1];
	const [verdict, text] = reviewer === "anchors" ? ["changes_requested", "The new divisor is wrong."] : ["approved", "No findings."];
	return { command: `ao review submit --session ${session} --run ${run} --verdict ${verdict} --body -${reviewer === "anchors" ? anchors : ""} <<'AO_REVIEW_EOF'\n${text}\nAO_REVIEW_EOF`, description: "Record the review" };
};

// LAB-BUSY never finishes: every answer is another short command.
const busyCommand = "sleep 25";
const sse = (res) => {
	res.writeHead(200, { "content-type": "text/event-stream" });
	return (type, data) => res.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`);
};
// The part of the OpenAI Responses API that Codex needs.
const responses = (body, res) => {
	const marker = /LAB-[A-Z0-9]+/.exec(JSON.stringify(body.input))?.[0] ?? "none";
	const names = (body.tools ?? []).map((t) => t.name ?? t.type);
	const name = ["exec_command", "shell_command", "shell"].find((n) => names.includes(n));
	const args = name === "exec_command" ? { cmd: busyCommand, yield_time_ms: 30000 } : { command: name === "shell" ? ["bash", "-lc", busyCommand] : busyCommand };
	const id = String(Date.now());
	const item = marker === "LAB-BUSY" && name
		? { type: "function_call", id: `fc_${id}`, call_id: `call_${id}`, name, arguments: JSON.stringify(args), status: "completed" }
		: { type: "message", id: `msg_${id}`, role: "assistant", status: "completed", content: [{ type: "output_text", text: "Done.", annotations: [] }] };
	note({ marker, api: "responses", status: 200, agentTurn: Boolean(name), tools: names, answer: name && marker === "LAB-BUSY" ? busyCommand : "Done." });
	const send = sse(res);
	const usage = { input_tokens: 1, input_tokens_details: { cached_tokens: 0 }, output_tokens: 1, output_tokens_details: { reasoning_tokens: 0 }, total_tokens: 2 };
	send("response.created", { response: { id: `resp_${id}`, status: "in_progress", output: [] } });
	send("response.output_item.added", { output_index: 0, item });
	send("response.output_item.done", { output_index: 0, item });
	send("response.completed", { response: { id: `resp_${id}`, status: "completed", output: [item], usage } });
	res.end();
};

createServer(async (req, res) => {
	let raw = "";
	for await (const chunk of req) raw += chunk;
	if (req.method === "POST" && req.url.startsWith("/v1/responses")) return responses(JSON.parse(raw), res);
	if (req.method !== "POST" || !req.url.startsWith("/v1/messages") || req.url.includes("count_tokens")) {
		res.writeHead(200, { "content-type": "application/json" });
		res.end(JSON.stringify({ input_tokens: 10, data: [] }));
		return;
	}
	const body = JSON.parse(raw);
	const all = body.messages.map((m) => textOf(m.content)).join("\n");
	const marker = /LAB-[A-Z0-9]+/.exec(all)?.[0] ?? "none";
	const shell = (body.tools ?? []).find((t) => /^(bash|shell)$/i.test(t.name))?.name;
	const agentTurn = Boolean(shell);
	const hasResult = (m) => Array.isArray(m.content) && m.content.some((b) => b.type === "tool_result");
	const toolDone = reviewer ? hasResult(body.messages.filter((m) => m.role === "user").at(-1)) : body.messages.some(hasResult);

	if (agentTurn && limits[marker] && !existsSync(recoverFlag)) {
		note({ marker, status: 429, body: limits[marker] });
		res.writeHead(429, { "content-type": "application/json", "x-should-retry": "false" });
		res.end(JSON.stringify({ type: "error", error: { type: "rate_limit_error", message: limits[marker] } }));
		return;
	}
	const reviewing = reviewer && agentTurn && all.includes("AO review task");
	if (!reviewing && agentTurn && (marker === "LAB-HANG" || all.includes("AO review task")) && !existsSync(recoverFlag)) {
		note({ marker, status: "accepted, never answered" });
		res.on("close", () => note({ marker, status: "client closed the request" }));
		return;
	}
	const busy = marker === "LAB-BUSY";
	const tool = reviewing ? submitCommand(all) : busy ? { command: busyCommand, description: "Run one step of the build" } : tools[marker];
	const useTool = agentTurn && tool && (busy || !toolDone);
	const block = useTool ? { type: "tool_use", id: `toolu_${Date.now()}`, name: shell, input: {} } : { type: "text", text: "" };
	const delta = useTool ? { type: "input_json_delta", partial_json: JSON.stringify(tool) } : { type: "text_delta", text: "Done." };
	const stop = useTool ? "tool_use" : "end_turn";
	note({ marker, status: 200, agentTurn, model: body.model, answer: useTool ? tool.command : "Done." });
	if (!body.stream) {
		res.writeHead(200, { "content-type": "application/json" });
		res.end(JSON.stringify({ id: "msg_lab", type: "message", role: "assistant", model: body.model, content: [{ type: "text", text: "Done." }], stop_reason: "end_turn", usage: { input_tokens: 1, output_tokens: 1 } }));
		return;
	}
	res.writeHead(200, { "content-type": "text/event-stream" });
	const send = (type, data) => res.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`);
	send("message_start", { message: { id: `msg_${Date.now()}`, type: "message", role: "assistant", model: body.model, content: [], stop_reason: null, usage: { input_tokens: 1, output_tokens: 1 } } });
	send("content_block_start", { index: 0, content_block: block });
	send("content_block_delta", { index: 0, delta });
	send("content_block_stop", { index: 0 });
	send("message_delta", { delta: { stop_reason: stop }, usage: { output_tokens: 5 } });
	send("message_stop", {});
	res.end();
}).listen(Number(port), "127.0.0.1");
