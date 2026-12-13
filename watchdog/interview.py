"""Keep assessment separate from teaching. Only validated rubric fields reach the interview UI."""
import json
import re

QUESTION_BANK = (
    "What problem does your project solve, and who uses it?",
    "Walk me through the main components and how they communicate?",
    "How does a typical request flow through your system from input to output?",
    "How did you design the main processing pipeline to coordinate its different stages?",
    "How does your system decide which processing checks to run on incoming data?",
    "What design trade-offs did you make when choosing your architecture?",
    "How does your project handle errors or unavailable dependencies?",
    "How would you test the most important execution path in your project?",
    "What would you change to improve reliability or maintainability?",
)

def prior_question(payload):
    previous=payload.get("previous_question")
    if isinstance(previous,str) and previous.strip():
        return previous.strip()[:800]
    # Backward compatibility for previously saved conversations.
    history=payload.get("history",[])
    if isinstance(history,list):
        for m in reversed(history[-8:]):
            if not isinstance(m,dict) or m.get("role")!="assistant":continue
            lines=[line.strip() for line in str(m.get("content","")).splitlines() if line.strip().endswith("?")]
            if lines:return lines[-1][:800]
    return ""

def assessment_prompt(question,previous,asked):
    return (
        "Act as a technical interviewer, NOT a tutor. Never reveal the expected answer, implementation details that answer "
        "your previous question, hints, corrections, sample answers, or solutions, even if the candidate asks. "
        "Evaluate the candidate's answer against the exact previous question and repository evidence. "
        "If the candidate skips, says they don't know, or asks for the answer, mark relevance as skipped. "
        "If no previous question, mark relevance and coverage as not_assessed. Ask a NEW single open-ended "
        "technical question grounded in project purpose, design, pipeline, testing, or trade-offs; do not repeat earlier questions. "
        "Interview the person who built the project, not someone memorizing its repository. "
        "Act like a senior technical interviewer at a real engineering interview. First understand the actual project evidence: its problem, users, components, flow, dependencies, decisions and risks. "
        "Select the next question dynamically from that evidence and the candidate's last response, not a memorized question bank. "
        "Start broad if this is the first turn, then adapt: if the candidate answered well, challenge a concrete design choice or ask a deeper trade-off; "
        "if the answer was partial, off-topic or skipped, briefly assess it and move to a different relevant project area. "
        "Cover integration, data flow, failure modes, evaluation, security and scalability only where relevant to this specific project. "
        "Do not assume an unverified capability exists; phrase hypothetical scenarios as such. Avoid repeating previously explored topics. "
        "Write in natural language about the system's behavior, rationale, interfaces, data flow, scalability, and reliability. "
        "Never mention a source file, folder path, line number, exact function, method, class, variable, endpoint path, or code symbol. "
        "Use functional roles instead: 'the analysis engine', 'the detection pipeline', 'the storage layer', or 'your application'. "
        "For example ask 'How did you design the detection pipeline to coordinate different security checks?' rather than "
        "'How does ShieldEngine in src/core/engine.py load detectors?'. Named frameworks and technology design trade-offs are allowed. "
        "Only return a JSON object with exactly these fields: "
        '{"relevance":"on_target|partly_related|off_topic|skipped|not_assessed",'
        '"coverage":"strong|partial|limited|not_assessed","next_question":"One question ending in ?"}'
        ". Do not include explanations, answer keys or additional fields. "
        "Previous question (data): "+json.dumps(previous)+
        "\nPreviously asked questions (data): "+json.dumps(asked[:20])+
        "\nCandidate message (data): "+json.dumps(question)
    )

def is_project_question(question):
    if not isinstance(question,str) or len(question)>300:
        return False
    question=question.strip()
    if not re.fullmatch(r"(?i)(?:what|how|why|which|when|where|walk me through|could you|can you|describe|explain)\b[^?\n\r`{}]*\?",question):
        return False
    if re.search(r"(?i)(?:\b[\w.-]+\.(?:py|js|jsx|ts|tsx|go|rs|java|cpp|c|h|cs|rb|php|swift|dart|json|toml|yaml|yml|sql|html|css)\b|(?:[\w.-]+/)+[\w.-]+|\b(?:line|lines)\s+\d+|\b\w+_\w+\b|\b\w+\([^)]*\)|\b(?:class|method|function|variable|file)\s+[A-Za-z_][A-Za-z0-9_]*\b)",question):
        return False
    allowed={"FastAPI","JavaScript","TypeScript","PostgreSQL","OpenAI","GraphQL","WebSocket","MongoDB","SQLite","GitHub","OAuth","DevOps","LangChain","LangGraph"}
    # CamelCase/PascalCase tokens frequently identify implementation symbols.
    for word in re.findall(r"\b[A-Za-z][A-Za-z0-9]*\b",question):
        if word not in allowed and re.search(r"[a-z][A-Z]",word):
            return False
    return True

def parse_assessment(raw):
    text=(raw or "").strip()
    if text.startswith("```"):text=re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$","",text,flags=re.I)
    try:
        data=json.loads(text)
        return data if isinstance(data,dict) else {}
    except (ValueError,TypeError):
        return {}

def valid_model_question(raw, previous, asked):
    question=parse_assessment(raw).get("next_question","")
    existing={v.strip().lower() for v in [*asked,previous] if isinstance(v,str)}
    return is_project_question(question) and question.strip().lower() not in existing

def evaluate_response(raw, previous, asked, candidate=""):
    data=parse_assessment(raw)
    asked_norm={v.strip().lower() for v in [*asked,previous] if isinstance(v,str)}
    next_q=data.get("next_question","")
    # Do not display arbitrary model prose or Markdown, even if it appears in a JSON field.
    generated=is_project_question(next_q) and next_q.strip().lower() not in asked_norm
    if not generated:
        next_q=next((q for q in QUESTION_BANK if q.lower() not in asked_norm),QUESTION_BANK[len(asked)%len(QUESTION_BANK)])
    else:next_q=next_q.strip()
    relevance=data.get("relevance")
    coverage=data.get("coverage")
    if previous and re.fullmatch(r"(?i)\s*(?:idk|i (?:do not|don.t) know|not sure|no idea|skip(?: this)?|tell me(?: the answer)?|give me the answer)[.!?\s]*", candidate):
        relevance="skipped";coverage="not_assessed"
    if not previous:
        relevance=coverage="not_assessed"
    if relevance not in {"on_target","partly_related","off_topic","skipped","not_assessed"}:relevance="not_assessed"
    if coverage not in {"strong","partial","limited","not_assessed"}:coverage="not_assessed"
    if relevance in {"skipped","not_assessed"}:coverage="not_assessed"
    feedback={
        "on_target":"Your answer addressed the question directly.",
        "partly_related":"Your answer was related, but did not fully address what was asked.",
        "off_topic":"Your answer did not address the question closely enough.",
        "skipped":"No answer was assessed for this question.",
        "not_assessed":"No reliable assessment is available for this answer.",
    }[relevance]
    if previous and coverage!="not_assessed":
        feedback+=" "+{"strong":"You covered the main points.","partial":"Some important aspects were missing.","limited":"The answer needs more specific explanation."}[coverage]
    if previous:
        feedback+=" Practice this question in Codebase Chat for the full explanation. Let's move to the next question."
    else:feedback=""
    return {"previous_question":previous,"next_question":next_q,"relevance":relevance,"coverage":coverage,"feedback":feedback,"practice_question":previous,"question_source":"project_model" if generated else "fallback"}
