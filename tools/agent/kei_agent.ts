#!/usr/bin/env bun
/**
 * kei_agent.ts — oh-my-pi(omp) 하네스 위에서 로컬 Qwen을 **도구 사용 에이전트**로 구동한다.
 *
 * 왜: 단발 RAG(검색 1회 → 생성 1회)는 첫 검색이 빗나가면 복구할 길이 없다. 에이전트는
 *     검색어를 바꿔 다시 찾고, 조문 전문·목차를 직접 열어 확인한 뒤 답한다.
 *
 * 경계(⛔): 도구는 RAG API의 **읽기 전용** 엔드포인트뿐이다(검색·조문 열람·목차 + input.records일 때 기록물 검색·열람).
 *   omp 기본 도구(bash·read·edit·web 등)·MCP·LSP·스킬·확장 탐색은 전부 끈다 — 이 에이전트는
 *   파일시스템도 인터넷도 만지지 않는다. 모델은 사내 Ollama(127.0.0.1)뿐.
 *
 * 입력(stdin JSON): {question, history[], system, api, token, model{baseUrl,id,contextWindow,maxTokens},
 *                    maxToolCalls, agentDir, temperature, seed?{context,sources,hint}}
 *   seed = 서비스 단발 경로와 같은 1차 검색 결과. 에이전트는 이 [근거]에서 출발해 부족할 때만 도구로 보충한다
 *          → 근거가 단발 경로의 상위집합이 된다(실측: 시드 없이 시작하면 9B가 도구를 건너뛰고 지어냈다).
 * 출력(stdout NDJSON): 진행 중 {type:"progress", stage:seed|check|tool|answer|verify, …} 여러 줄 →
 *   마지막 줄 {type:"result", answer, draft, absent[], evidence[{tool,args,context,sources}], toolCalls[], ms, error?}
 */
import { mkdirSync, writeFileSync } from "node:fs";
import {
	createAgentSession,
	discoverAuthStorage,
	ModelRegistry,
	SessionManager,
} from "@oh-my-pi/pi-coding-agent";

type Src = Record<string, unknown>;
type Evidence = { tool: string; args: Record<string, unknown>; context: string; sources: Src[] };

const input = JSON.parse(await Bun.stdin.text());
const t0 = Date.now();
const PROVIDER = "kei-local";
const evidence: Evidence[] = [];
const toolCalls: { tool: string; args: Record<string, unknown>; ms: number; chars: number; failed?: boolean }[] = [];
const seen = new Set<string>();
const maxCalls: number = input.maxToolCalls ?? 4;
// 기록물 도구(2026-11-13, docs/75 §15) — 서버가 켰을 때만. 규정 도구 한도와 따로 센다(검색·열람 각 2회).
const RECORD_TOOLS = new Set(["search_records", "read_record"]);
const recordCaps: Record<string, number> = {
	search_records: input.maxRecordSearch ?? 2,
	read_record: input.maxRecordRead ?? 2,
};

// 격리된 omp 홈 — 사용자 ~/.omp 설정·자격증명·세션과 섞이지 않게(PI_CODING_AGENT_DIR와 같은 값).
const agentDir: string = input.agentDir;
mkdirSync(agentDir, { recursive: true });
writeFileSync(
	`${agentDir}/models.yml`,
	[
		"providers:",
		`  ${PROVIDER}:`,
		`    baseUrl: ${input.model.baseUrl}`,
		"    api: openai-completions",
		"    apiKey: ollama-local",
		"    models:",
		`      - id: "${input.model.id}"`,
		"        name: KEI Qwen (agent)",
		"        reasoning: false",
		"        input: [text]",
		`        contextWindow: ${input.model.contextWindow ?? 32768}`,
		`        maxTokens: ${input.model.maxTokens ?? 2048}`,
		"        compat:",
		"          supportsDeveloperRole: false",
		"          supportsStore: false",
		"          supportsReasoningEffort: false",
		"          maxTokensField: max_tokens",
		// Ollama /v1에서 사고 끄기는 reasoning_effort:none만 유효(rag_core._gen_extra 실측과 동일)
		"          extraBody:",
		"            reasoning_effort: none",
		"            think: false",
		"            keep_alive: -1",
		// omp는 temperature를 안 보낸다 → 모델 기본(고온)으로 돌아 외국어 파편·비결정 도구 호출이 났다(실측).
		// 서비스 단발 경로와 같은 0.1로 고정.
		`            temperature: ${input.temperature ?? 0.1}`,
		"",
	].join("\n"),
);

async function callApi(path: string, body: Record<string, unknown>) {
	const r = await fetch(`${input.api}${path}`, {
		method: "POST",
		headers: { "Content-Type": "application/json", "X-KEI-Agent-Token": input.token },
		body: JSON.stringify(body),
	});
	if (!r.ok) throw new Error(`${path} HTTP ${r.status}`);
	return (await r.json()) as { text: string; sources?: Src[]; failed?: boolean };
}

const SEP = "\n\n---\n\n"; // rag_core 근거 블록 구분자
const head = (b: string) => (b.trim().split("\n", 1)[0] ?? "").trim();
const seenHeads = new Set<string>();

function textResult(text: string, details?: unknown) {
	return { content: [{ type: "text" as const, text }], details };
}

/** 도구 공통 래퍼 — 호출 한도·중복 호출 차단·근거 수집을 한 곳에서. */
function makeTool(
	name: string,
	label: string,
	description: string,
	parameters: Record<string, unknown>,
	path: string,
	mapArgs: (p: Record<string, string>) => Record<string, unknown>,
) {
	return {
		name,
		label,
		description,
		parameters,
		loadMode: "essential" as const,
		approval: "read" as const,
		async execute(_id: string, params: Record<string, string>) {
			const args = mapArgs(params);
			const key = `${name}:${JSON.stringify(args)}`;
			const isRec = RECORD_TOOLS.has(name);
			const used = toolCalls.filter(c => (isRec ? c.tool === name : !RECORD_TOOLS.has(c.tool))).length;
			const cap = isRec ? recordCaps[name] : maxCalls;
			if (used >= cap) {
				return textResult(
					`${isRec ? "기록물 " : ""}도구 호출 한도(${cap}회)에 도달했습니다. 더 찾지 말고 지금까지 받은 [근거]만으로 최종 답변을 작성하세요.`,
				);
			}
			if (seen.has(key)) {
				return textResult("이미 같은 인자로 호출했습니다. 다른 검색어를 쓰거나, 지금까지의 [근거]로 답하세요.");
			}
			seen.add(key);
			// 기록물 질의·문서ID는 진행 이벤트·호출 이력에 싣지 않는다(이름·소요·성공 여부만)
			const shown = isRec ? {} : args;
			progress("tool", isRec ? { tool: name } : { tool: name, args });
			const t = Date.now();
			try {
				const res = await callApi(path, args);
				if (res.failed) {
					toolCalls.push({ tool: name, args: shown, ms: Date.now() - t, chars: 0, failed: true });
					return textResult(res.text);
				}
				// 이미 [근거]에 있는 블록은 다시 싣지 않는다 — 실측: 검색마다 시드와 같은 조문이 되돌아와
				// 문맥이 부풀고(Vulkan prefill이 병목) 2턴 시나리오 1문항이 450초 걸렸다.
				const fresh = res.text.split(SEP).filter(b => !seenHeads.has(head(b)));
				fresh.forEach(b => seenHeads.add(head(b)));
				const text = fresh.join(SEP).trim();
				const srcs = (res.sources ?? []).filter(s => fresh.some(b => head(b).includes(String(s.tag ?? "\u0000"))));
				toolCalls.push({ tool: name, args: shown, ms: Date.now() - t, chars: text.length });
				if (!text) {
					return textResult("새 근거 없음 — 이미 [근거]에 있는 조문만 나왔습니다. 다른 문서 용어로 찾거나, 지금 [근거]로 답하세요.");
				}
				evidence.push({ tool: name, args: shown, context: text, sources: srcs });
				return textResult(text);
			} catch (e) {
				toolCalls.push({ tool: name, args: shown, ms: Date.now() - t, chars: 0, ...(isRec ? { failed: true } : {}) });
				return textResult(`도구 오류: ${(e as Error).message}`);
			}
		},
	};
}

const regTools = [
	makeTool(
		"search_regs",
		"규정 검색",
		"KEI 사내 규정·업무가이드·시스템(ERP 등) 매뉴얼·용어집을 의미 검색해 관련 조문 원문 블록을 돌려준다. " +
			"검색어는 규정 원문에 나올 법한 문서 용어로 쓴다(예: '국내출장 일비 지급 기준', '연차휴가 사용 촉진').",
		{
			type: "object",
			properties: { query: { type: "string", description: "검색어(한국어, 규정 문서 용어 위주)" } },
			required: ["query"],
		},
		"/v1/agent/search",
		p => ({ query: String(p.query ?? "").trim() }),
	),
	makeTool(
		"read_article",
		"조문 열람",
		"규정명과 조(예: '제18조', '별표 2')를 지정해 그 조문의 **전문**을 읽는다. 검색 결과가 잘렸거나(일부), " +
			"본문이 다른 조·별표를 인용할 때 그 원문을 확인하는 데 쓴다.",
		{
			type: "object",
			properties: {
				regulation: { type: "string", description: "규정명(검색 결과 대괄호 안의 이름 그대로)" },
				article: { type: "string", description: "조 라벨 — 예: '제18조', '별표 2'" },
			},
			required: ["regulation", "article"],
		},
		"/v1/agent/article",
		p => ({ regulation: String(p.regulation ?? "").trim(), article: String(p.article ?? "").trim() }),
	),
	makeTool(
		"list_articles",
		"규정 목차",
		"규정명을 주면 그 규정의 조문 목차(조 번호와 제목)를 돌려준다. 어느 조를 열어야 할지 모를 때 쓴다.",
		{
			type: "object",
			properties: { regulation: { type: "string", description: "규정명" } },
			required: ["regulation"],
		},
		"/v1/agent/toc",
		p => ({ regulation: String(p.regulation ?? "").trim() }),
	),
];

// 통합 지식(2026-12-14, docs/75 §17) — 서버가 켰을 때(input.kb) 도구를 통합 지식 중심으로 바꾼다.
// read_article(조문·별표 전문)은 그대로 둔다(금액표 전체는 단락보다 조문 열람이 정확하다).
const kbTools = [
	makeTool(
		"search_kb",
		"통합 지식 검색",
		"KEI 행정 통합 지식에서 찾는다. 정리 카드(규정·가이드·ERP 도움말·기록물 관행에 흩어진 규칙을 한 장으로 꿴 것, 담당자 확인 전)와 " +
			"원문 단락 목록(id)을 돌려준다. 검색어는 업무 용어로 쓴다(예: '국외출장 숙박비 상한', '회의비 식대 기준').",
		{
			type: "object",
			properties: { query: { type: "string", description: "검색어(한국어, 업무 용어 위주)" } },
			required: ["query"],
		},
		"/v1/agent/kb_search",
		p => ({ query: String(p.query ?? "").trim() }),
	),
	makeTool(
		"read_source",
		"원문 단락 읽기",
		"원문 단락 id('d:…#숫자' — search_kb 결과·정리 카드의 '읽을 단락' 그대로)로 규정·가이드 원문 단락 전문을 읽는다. " +
			"금액·기한·조건을 단정하기 전에 원문을 확인할 때 쓴다.",
		{
			type: "object",
			properties: { id: { type: "string", description: "단락 id(예: d:32d48b671779#10)" } },
			required: ["id"],
		},
		"/v1/agent/kb_read",
		p => ({ id: String(p.id ?? "").trim() }),
	),
	...regTools.filter(t => t.name === "read_article"),
	makeTool(
		"open_card",
		"정리 카드 열기",
		"정리 카드 id(c숫자)로 카드 전체를 본다: 문장마다 근거 자료와 읽을 단락 id, 근거끼리 어긋나는 곳, 건마다 직접 확인할 값.",
		{
			type: "object",
			properties: { id: { type: "string", description: "카드 id(예: c773)" } },
			required: ["id"],
		},
		"/v1/agent/kb_card",
		p => ({ id: String(p.id ?? "").trim() }),
	),
	makeTool(
		"playbook",
		"일 처리 안내",
		"하려는 일(예: 국외출장 정산, 회의 결과보고, 자문비 지급)을 주면 그 일에 볼 것을 준다: 지금 기준·계산식·직접 확인할 값·관련 결재 서식. " +
			"절차·정산·결재 질문에 쓴다.",
		{
			type: "object",
			properties: { task: { type: "string", description: "하려는 일(짧게)" } },
			required: ["task"],
		},
		"/v1/agent/kb_playbook",
		p => ({ task: String(p.task ?? "").trim() }),
	),
];

const tools = [
	...(input.kb ? kbTools : regTools),
	...(input.records
		? [
				makeTool(
					"search_records",
					"기록물 검색",
					"KEI가 실제로 생산·접수한 **기록물**(문서 기록 약 46.7만 건)을 검색한다. 과거 처리 사례·선례·관련 공문·" +
						"문서번호·담당 부서를 찾을 때만 쓴다(규정·기준은 search_regs). 결과는 '과거 처리 사례(규정 아님)'이며 " +
						"문서마다 제목·문서일자·부서·문서ID가 붙는다. 한 답변에 2회까지.",
					{
						type: "object",
						properties: {
							query: { type: "string", description: "검색어(질문·키워드·문서번호)" },
							exact: { type: "boolean", description: "문서번호·과제번호 정확 일치 검색이면 true" },
							date_from: { type: "string", description: "문서일자 시작 YYYYMMDD(선택)" },
							date_to: { type: "string", description: "문서일자 끝 YYYYMMDD(선택)" },
							gubun: { type: "string", description: "생산 또는 접수(선택)" },
							dept: { type: "string", description: "부서명 일부(선택)" },
						},
						required: ["query"],
					},
					"/v1/agent/records",
					p => {
						const o: Record<string, unknown> = { query: String(p.query ?? "").trim() };
						if (String(p.exact) === "true") o.exact = true;
						for (const k of ["date_from", "date_to", "gubun", "dept"]) if (p[k]) o[k] = String(p[k]).trim();
						return o;
					},
				),
				makeTool(
					"read_record",
					"기록물 열람",
					"search_records 결과의 문서ID로 기록물 원문(본문·첨부 파일명)을 읽는다. '본문 없음(제목만)' 기록물은 " +
						"제목만으로 내용을 짐작하지 않는다. 한 답변에 2회까지.",
					{
						type: "object",
						properties: { doc_id: { type: "string", description: "search_records 결과의 문서ID 그대로" } },
						required: ["doc_id"],
					},
					"/v1/agent/record",
					p => ({ doc_id: String(p.doc_id ?? "").trim() }),
				),
			]
		: []),
];

// 시험용: 도구 목록만 내고 끝낸다(모델 호출 없음) — 켜기/끄기 회귀(test_kure_records.py)
if (input.dryTools) {
	process.stdout.write(`${JSON.stringify({ type: "tools", names: tools.map(t => t.name) })}\n`);
	process.exit(0);
}

function emit(obj: Record<string, unknown>) {
	process.stdout.write(`\n${JSON.stringify(obj)}\n`);
}

/** 진행 단계 실시간 보고(NDJSON 한 줄) — 채팅 화면이 '검색 중…·열람 중…'을 보여 주는 재료(docs/74 §7). */
function progress(stage: string, detail: Record<string, unknown> = {}) {
	process.stdout.write(`${JSON.stringify({ type: "progress", stage, ...detail, ms: Date.now() - t0 })}\n`);
}

try {
	const authStorage = await discoverAuthStorage(agentDir);
	const modelRegistry = new ModelRegistry(authStorage);
	await modelRegistry.refresh("offline");
	const model = modelRegistry.find(PROVIDER, input.model.id);
	if (!model) throw new Error(`모델 미발견: ${PROVIDER}/${input.model.id}`);

	const { session } = await createAgentSession({
		cwd: agentDir,
		agentDir,
		authStorage,
		modelRegistry,
		model,
		thinkingLevel: "off",
		systemPrompt: [input.system],
		customTools: tools as never,
		toolNames: tools.map(t => t.name),
		restrictToolNames: true,
		allowRestrictedCustomTools: true,
		disableExtensionDiscovery: true,
		enableMCP: false,
		enableLsp: false,
		enableIrc: false,
		skipPythonPreflight: true,
		skills: [],
		rules: [],
		contextFiles: [],
		promptTemplates: [],
		slashCommands: [],
		sessionManager: SessionManager.inMemory(),
		bindProcessState: false,
	});

	// 멀티턴: 이전 대화는 질문 앞에 맥락으로만 붙인다(사실 근거는 이번 도구 결과에서만 — SYSTEM 규칙 6).
	const hist = (input.history ?? []) as { role: string; content: string }[];
	const prefix = hist.length
		? `[이전 대화]\n${hist.map(h => `${h.role === "user" ? "사용자" : "도우미"}: ${h.content}`).join("\n")}\n\n`
		: "";
	const seed = input.seed as { context: string; sources: Src[]; hint?: string; kb?: number } | undefined;
	if (seed?.context) {
		evidence.push({ tool: "seed", args: {}, context: seed.context, sources: seed.sources ?? [] });
		seed.context.split(SEP).forEach(b => seenHeads.add(head(b)));
		const kbN = seed.kb ?? 0;
		progress("seed", { n: Math.max(0, (seed.sources ?? []).length - kbN), ...(kbN ? { kb: kbN } : {}) });
	}
	const seedPart = seed?.context
		? `\n\n[근거]\n${seed.context}${seed.hint ? `\n\n[추가 확인 후보]\n${seed.hint}` : ""}`
		: "";
	const lastText = () => {
		const msgs = session.messages as { role: string; content?: unknown }[];
		const last = [...msgs].reverse().find(m => m.role === "assistant");
		const parts = Array.isArray(last?.content) ? (last!.content as { type: string; text?: string }[]) : [];
		return parts.filter(p => p.type === "text").map(p => p.text ?? "").join("").trim();
	};

	// 2단 프로토콜(실측: 시드 근거를 주고 한 번에 답하게 하면 9B가 '확인되지 않습니다'를 쓰면서도
	// 도구를 거의 부르지 않았다). ① 점검 턴 — 질문 항목별로 근거 유무를 표시하고 빈 곳만 도구로 메운다.
	// ② 답변 턴 — 같은 세션(도구 결과가 문맥에 남음)에서 서비스 규칙대로 최종 답변. 점검 텍스트는 버린다.
	let checkNote = "";
	let nudged = false;
	let draft = "";
	let absent: string[] = [];
	if (input.checkPrompt) {
		const before = toolCalls.length;
		progress("check");
		await session.prompt(`${prefix}[질문]\n${input.question}${seedPart}\n\n${input.checkPrompt}`);
		checkNote = lastText();
		// 실측(2026-10-06): 점검에서 '없음'을 표시하고 "도구 사용 계획: search_regs(…)"라고 **글로만** 쓴 채
		// 실제 호출 없이 턴을 끝냈다 → 최종 답이 '확인되지 않습니다'. 그런 경우에만 1회 재촉한다.
		if (toolCalls.length === before && /없음|search_regs|read_article|list_articles|search_records|read_record|search_kb|read_source|open_card|playbook/.test(checkNote)) {
			nudged = true;
			await session.prompt(
				input.nudgePrompt ??
					"계획만 쓰지 말고 지금 바로 도구를 실제로 호출해 '없음' 항목을 찾아라(설명 문장 금지). 더 찾을 곳이 없으면 '점검 완료'라고만 써라.",
			);
		}
		progress("answer");
		// 기록물을 실제로 읽었을 때만 기록물 사용 규칙을 다시 짚는다(규정만 쓴 답변의 프롬프트는 그대로)
		const usedRecords = evidence.some(e => RECORD_TOOLS.has(e.tool));
		await session.prompt(usedRecords && input.recordsFinal ? `${input.finalPrompt}\n${input.recordsFinal}` : input.finalPrompt);
	} else {
		progress("answer");
		await session.prompt(`${prefix}[질문]\n${input.question}${seedPart}`);
	}
	let answer = lastText();

	// ③ 검증 턴(2026-10-07, 10-07 회차 미정답 24건 분석): 미정답의 과반이 '다른 대상의 조문을 끌어와
	// 답함'(명상실 질문에 휴양시설·콘도 조항 등)이고, 다음이 '근거에 없는 조건 덧붙임'·'있는 근거를
	// 없다고 함'이었다. 초안을 근거 원문과 대조해 고쳐 쓰게 하고, 질문 핵심어 중 근거에 없는 말을
	// 결정적으로 짚어 준다(형태소 분석 — LLM 0회). 힌트는 판단 재료일 뿐 거부 지시가 아니다
	// (일상어 질문은 근거와 단어가 달라도 정답일 수 있다).
	if (input.verifyPrompt && answer) {
		draft = answer;
		try {
			const ctx = evidence.map(e => e.context).join(SEP);
			absent = ((await callApi("/v1/agent/absent", { question: input.question, context: ctx })) as unknown as
				{ terms?: string[] }).terms ?? [];
		} catch {
			absent = [];
		}
		const hint = absent.length
			? `\n\n[참고 — 자동 점검] 질문의 핵심어 중 지금까지의 [근거]에 한 번도 나오지 않는 말: ${absent.join(", ")}. ` +
				"근거가 이 대상을 다른 이름으로 다루는지(예: 일상어 '밥값' = 문서어 '식비') 확인하고, " +
				"다른 대상의 규정이라면 끌어오지 말라."
			: "";
		progress("verify");
		const recV = evidence.some(e => RECORD_TOOLS.has(e.tool)) && input.recordsVerify ? input.recordsVerify : "";
		await session.prompt(`${input.verifyPrompt}${recV}${hint}`);
		const revised = lastText();
		// 9B가 검증 '과정'을 쓰거나 비정상적으로 짧게 끝내면 초안을 유지한다(빈 답·메타 서술 방지).
		if (revised && revised.length >= draft.length * 0.3 && !/^(검증|수정|대조|초안)/.test(revised)) {
			answer = revised.split("\n").filter(l => !/초안/.test(l)).join("\n").trim();
		}
	}
	emit({ type: "result", answer, draft, absent, checkNote, nudged, evidence, toolCalls, ms: Date.now() - t0 });
	await session.dispose?.();
} catch (e) {
	emit({ type: "result", answer: "", evidence, toolCalls, ms: Date.now() - t0, error: String((e as Error)?.stack ?? e) });
}
process.exit(0);
