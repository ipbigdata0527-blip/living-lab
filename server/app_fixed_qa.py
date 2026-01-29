# app_fixed_qa.py (자연어 확장판 / 고정답변 미니 챗 서버)
from flask import Flask, request, jsonify, Response
from flask_cors import CORS
import os, re, unicodedata
import difflib, random
from datetime import datetime


app = Flask(__name__)
CORS(app)

# ---------------------- 유틸: 정규화 ----------------------
_PUNCT = re.compile(r"[^\w\s\-\/]+", re.UNICODE)
_MULTI_SPACE = re.compile(r"\s+")
IPC_PATTERN = re.compile(r"\b([A-H][0-9]{2}[A-Z](?:[\-\/]?\d{2,})?)\b", re.IGNORECASE)

def normalize_text(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.casefold()
    s = _PUNCT.sub(" ", s)
    s = _MULTI_SPACE.sub(" ", s).strip()
    return s

def kr_trim_particles(s: str) -> str:
    remove_tokens = [
        "해주세요","해줘","해 주세요","알려줘","알려 주","궁금","좀","요","줘","줘요",
        "설명","설명해","무엇","뭐야","뭔지","머임","뭔가","가르쳐","보고싶","보여줘",
        "추천","정리","정리해","요약","요약해","볼래","볼수","볼 수","있니","있나요",
    ]
    t = s
    for tk in remove_tokens:
        t = t.replace(tk, " ")
    return _MULTI_SPACE.sub(" ", t).strip()

def norm(text: str) -> str:
    return kr_trim_particles(normalize_text(text))

# ---------------------- 마크다운 → HTML ----------------------
# 안전하게 변환(이스케이프 후 패턴 교체)
_HTML_ESCAPE_MAP = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
}

def _esc(s: str) -> str:
    return s.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")

_BOLD = re.compile(r"\s\*(.+?)\*\*")
_ITALIC = re.compile(r"\*(.+?)\*")
_CODE = re.compile(r"`(.+?)`")

def md_to_html(text: str) -> str:
    # 1) HTML 이스케이프
    t = _esc(text)
    # 2) 간단 마크다운 치환
    t = _BOLD.sub(r"<strong>\1</strong>", t)
    t = _ITALIC.sub(r"<em>\1</em>", t)
    t = _CODE.sub(r"<code>\1</code>", t)
    # 3) 줄바꿈 → <br>
    t = t.replace("\n", "<br>")
    return t

# ---------------------- 고정 답변 ----------------------
ANSWERS = {
    "greet": (
        "안녕하세요! 대시보드 Q&A입니다 😊\n\n"
        "예) \"IPC 상위\", \"출원인 Top\", \"연도별 추세\", \"키워드\", \"IPC SNA\"\n"
        "또는 \"G06Q\"처럼 IPC 코드를 직접 입력해도 돼요."
    ),
    "help": (
        "도움말이에요 📘\n\n"
        "• IPC 상위/분포: \"ipc\", \"ipc 상위\", \"ipc 분포\"\n"
        "• 출원인 Top: \"출원인 top\", \"신청인 상위\", \"기업 상위\"\n"
        "• 연도별 추세: \"연도별\", \"추세\", \"출원건수 추이\"\n"
        "• 키워드/테크토픽: \"키워드\", \"워드클라우드\", \"ipc 테크토픽\"\n"
        "• IPC SNA: \"sna\", \"네트워크\", \"관계\"\n"
        "• IPC 코드 직접 질의: 예) \"G06Q\", \"B60L\", \"A62C\"\n\n"
        "오른쪽 상단 버튼으로 Q&A 패널을 열고 닫을 수 있어요."
    ),
    "ipc_top": (
        "📊 IPC 분포/상위 안내\n"
        "대시보드의 ‘IPC 분포’(워드클라우드/막대)에서 상대적으로 비중이 큰 IPC를 확인할 수 있어요.\n"
        "예시: G06Q(디지털 데이터 처리/비즈니스), B60L(전기 차량 추진), "
        "B60R(차량 부속구), A62C(소방) 등이 자주 상위권입니다.\n"
        "워드/막대의 크기가 클수록 비중이 큼을 의미합니다."
    ),
    "applicant_top": (
        "🏢 출원인 Top 안내\n"
        "‘Applicant Name’ 상위 막대 차트에서 최근 출원건수가 많은 출원인을 볼 수 있어요.\n"
        "막대 오른쪽 숫자가 출원건수이니, 상단부터 하단으로 순위를 확인하세요."
    ),
    "trend": (
        "📈 연도별 출원건수 추세\n"
        "좌측 상단 ‘출원건수 및 증감률’에서 연도별 출원 추세와 증감률을 함께 볼 수 있습니다.\n"
        "기둥: 출원건수 / 선: 증감률(%). 특정 연도를 클릭하면 하단 상세도 연동됩니다."
    ),
    "keyword": (
        "🧩 키워드/테크토픽\n"
        "‘연도별 키워드 분포’와 ‘IPC 테크토픽 분포’ 워드클라우드에서 핵심 키워드/토픽을 빠르게 파악할 수 있어요.\n"
        "글자 크기가 클수록 등장 빈도/가중치가 높음을 의미합니다. 연도 필터로 변화를 비교해보세요."
    ),
    "sna": (
        "🕸️ IPC SNA(네트워크) 설명\n"
        "원형 네트워크에서 노드=IPC, 엣지=두 IPC의 공동출현을 의미합니다.\n"
        "선이 굵고 진할수록 함께 등장한 횟수(Value)가 큼을 뜻하며, 색상은 IPC 섹션(A~H)입니다.\n"
        "어떤 기술이 함께 묶여 나타나는지와 중심 IPC를 직관적으로 볼 수 있어요."
    ),
    "unknown": (
        "질문을 이해하지 못했어요 😅\n"
        "예) \"ipc\", \"출원인 top\", \"연도별 추세\", \"키워드\", \"sna\" 또는 \"G06Q\" 같이 IPC 코드를 입력해보세요."
    ),
}

IPC_GUIDE = {
    "A": "섹션 A: 인체필요품/생활(의료, 소방 포함)",
    "B": "섹션 B: 처리/조작(기계/엔지니어링)",
    "C": "섹션 C: 화학/야금",
    "D": "섹션 D: 섬유/종이",
    "E": "섹션 E: 고정구조/건설",
    "F": "섹션 F: 기계공학/조명/난방/무기/폭파",
    "G": "섹션 G: 물리(측정, 광학, 컴퓨팅 포함)",
    "H": "섹션 H: 전기",
}
MAJOR_IPC_HINT = {
    "G06Q": "디지털 데이터 처리/비즈니스(결제, 물류, 관리 시스템 등)",
    "B60L": "전기 차량 추진/구동",
    "B60R": "차량 부속구(센서, 카메라, 안전장치 등)",
    "A62C": "소방/안전",
}

# ---------- 랜덤 답변 후보들 ----------
R_GREET = [
    "**안녕하세요!** 대시보드 Q&A입니다 😊\n\n무엇이든 편하게 물어보세요.\n예) *“IPC 상위”, “출원인 Top”, “연도별 추세”, “IPC SNA 설명”*",
    "반가워요! 대시보드의 흐름을 짚어 드릴게요 🙌\n예) *G06Q*, *출원인 Top*, *연도별*, *키워드*",
]
R_HELP = [
    "📘 *도움말*\n- IPC 상위/분포: `ipc`, `ipc 상위`\n- 출원인 Top: `출원인 top`, `기업 상위`\n- 연도별 추세: `연도별`, `추세`, `증감률`\n- 키워드/테크토픽: `키워드`, `워드클라우드`\n- IPC SNA: `sna`, `네트워크`\n- IPC코드 직접: 예) `G06Q`, `B60L`\n\n오른쪽 상단 버튼으로 패널을 열고 닫을 수 있어요.",
    "ℹ️ *사용 가이드*\n`ipc / 출원인 / 연도별 / 키워드 / sna / G06Q`처럼 간단히 쳐 보세요.\n필터를 바꾸면 하단 상세가 함께 바뀝니다.",
]
R_IPC_TOP = [
    "📊 *IPC 분포/상위*\n워드클라우드/막대에서 **굵고 큰 항목**이 상위입니다.\n최근에는 **G06Q(디지털 데이터 처리)**, **B60L(전기차 추진)**, **B60R(차량 부속구)**, **A62C(소방)** 축이 두드러집니다.",
    "📊 *IPC 상위 요약*\n상단 막대 그래프 기준으로 **전기차/데이터 처리** 축이 강세입니다.\n예: B60L ≈ 112건, 예측·데이터처리(G06Q 계열) ≈ 99건, 기타 ≈ 90건, B60R ≈ 63건.",
    "📊 *IPC 분포 읽는 법*\n글자 크기=비중, 색=섹션(A~H).\nG 계열(컴퓨팅/측정)과 B60 계열(차량)이 중심 허브로 보입니다.",
]
R_APPLICANT_TOP = [
    "🏢 *출원인 상위*\n막대 오른쪽 숫자가 출원건수예요. 상위권에 **주식회사 유라코퍼레이션**, **키커트 악티엔게젤샤프트**, **현대모비스(주)** 등이 자주 보입니다.",
    "🏢 *출원인 Top 해석*\n최근엔 대기업·부품사·전장 분야가 강세입니다.\n상위 막대를 클릭하면 하단 특허 목록까지 연동돼 상세 확인이 쉬워져요.",
    "🏢 *출원 집중도*\n상/중상위 몇 개 기업에 출원이 **집중**되는 패턴이 보입니다.\n협력/경쟁 포인트를 함께 검토해 보세요.",
]
R_TREND = [
    "📈 *연도별 추세*\n2020~2021은 보합(약 +0.9%), **2022년 -26.5%**로 하락, 2023년 소폭 반등(약 +7.6%).\n**2024~2025 급감**은 ‘데이터 수집 미완’ 가능성도 큽니다(부분 집계 주의).",
    "📈 *출원건수 & 증감률*\n기둥=건수, 선=증감률(%).\n특정 연도를 클릭하면 아래 표/워드클라우드도 같이 필터링돼 맥락 파악이 빨라집니다.",
    "📈 *포인트*\n최근 수치 급감은 **집계 시점 차이**일 확률이 큽니다. 같은 연도 기준에서 기업 간 상대 비교를 추천해요.",
]
R_KEYWORD = [
    "🧩 *키워드 분포*\n최근 워드클라우드는 **“자동차·전기·충전·제어·데이터”** 축이 큽니다.\n연도 필터로 키워드가 *전장/배터리/제어/AI·데이터*로 이동하는 흐름을 볼 수 있어요.",
    "🧩 *테크토픽(IPC 기반)*\n‘예측 데이터 처리’, ‘전기 차량 추진’, ‘차량 조명/부속’ 주제가 크게 나타납니다.\n글자가 클수록 등장 빈도/가중치가 높다는 뜻이에요.",
]
R_SNA = [
    "🕸️ *IPC SNA*\n원형 네트워크에서 **선이 굵을수록 공동출현 횟수(Value)**가 큽니다.\n하단부 G계열(예: G06V-020 주변)이 **허브**처럼 보이고, B60L/B60R으로 **강한 연결**이 뻗습니다.",
    "🕸️ *연결 해석*\n색=섹션(A~H), 원 크기=노드 강도.\n차량(집중) ↔ 데이터/컴퓨팅(허브) 연계가 두드러져 **전장+데이터 융합** 트렌드를 시사합니다.",
]

# 인사/도움말/알수없음
R_UNKNOWN = [
    "질문을 잘 못 알아들었어요 😅\n예) `ipc`, `출원인 top`, `연도별`, `키워드`, `sna` 또는 `G06Q`처럼 물어보세요.",
    "조금만 다르게 물어봐 주실래요? 예) *IPC 상위*, *출원인 Top*, *G06Q*",
]


# ---------------------- 의도 키워드 ----------------------
INTENT_LEXICON = {
    "greet": {"안녕","안녕하세요","hello","hi","하이","헬로","ㅎㅇ"},
    "help":  {"help","도움","헬프","메뉴얼","매뉴얼","사용법","가이드","설명","어떻게","무엇을","manual"},
    "ipc":   {"ipc","아이피시","IPC","icp","ipc분포","ipc상위","ipc 상위","ipctop","ipc top"},
    "applicant": {"출원인","기업","회사","applicant","톱출원인","출원인톱","top출원인","출원인 top","출원인top","출원인 Top","신청인","상위출원인","출원인상위","출원인 상위"},
    "trend": {"연도별","트렌드","트랜드","추세","추이","증감률","trend","년도별","연도추이","연도별 추이","연간","연도별 추세"},
    "keyword": {"키워드","워드클라우드","wordcloud","토픽","topic","테크토픽","핵심어","keyword"},
    "sna": {"sna","네트워크","network","관계","연결","링크","엣지","IPC SNA","ipc sna"},
}

def fuzzy_has(wordset, qtokens, cutoff=0.85):
    for qt in qtokens:
        if qt in wordset:
            return True
        if difflib.get_close_matches(qt, wordset, n=1, cutoff=cutoff):
            return True
    return False

def extract_year_hint(qn: str) -> str | None:
    now = datetime.now()
    m = re.search(r"\b(20\d{2})\b", qn)
    if m:
        return m.group(1)
    if "올해" in qn:
        return str(now.year)
    if "작년" in qn:
        return str(now.year - 1)
    if "최근" in qn:
        return "최근"
    return None

# ---------------------- 의도 추정 ----------------------
def pick_intent(q: str):
    qn = norm(q)
    tokens = qn.split()

    if fuzzy_has(INTENT_LEXICON["greet"], tokens) or qn in {"hi","hello"}:
        return "greet", None
    if fuzzy_has(INTENT_LEXICON["help"], tokens) or qn in {"help","도움"}:
        return "help", None

    m = IPC_PATTERN.search(q)
    if m:
        return "ipc_code", m.group(1).upper()

    if fuzzy_has(INTENT_LEXICON["ipc"], tokens) or "ipc" in qn:
        return "ipc_top", extract_year_hint(qn)
    if fuzzy_has(INTENT_LEXICON["applicant"], tokens):
        return "applicant_top", extract_year_hint(qn)
    if fuzzy_has(INTENT_LEXICON["trend"], tokens):
        return "trend", extract_year_hint(qn)
    if fuzzy_has(INTENT_LEXICON["keyword"], tokens):
        return "keyword", extract_year_hint(qn)
    if fuzzy_has(INTENT_LEXICON["sna"], tokens):
        return "sna", None

    return "unknown", None

# ---------------------- 응답 생성 ----------------------
def with_year_hint(text: str, year_hint: str | None) -> str:
    if not year_hint:
        return text
    if year_hint == "최근":
        return f"{text}\n\n※ ‘연도’ 필터를 *최근 연도*로 맞추면 최신 경향만 볼 수 있어요."
    return f"{text}\n\n※ ‘연도’ 필터를 **{year_hint}년**으로 설정해 해당 연도의 지표를 확인해 보세요."

def pick_random(pool:list[str]) -> str:
    return random.choice(pool)
    # if year_hint == "최근":
    #     suffix = "\n\n※ ‘연도’ 필터를 ‘최근 연도’로 맞추면 최신 경향만 볼 수 있어요."
    # else:
    #     suffix = f"\n\n※ ‘연도’ 필터를 {year_hint}년으로 설정하여 해당 연도의 지표를 확인해 보세요."
    # return f"{text}{suffix}"

def answer_for(intent: str, slot):
    if intent == "ipc_code":
        code = slot
        sec = code[0] if code else None
        sec_txt = IPC_GUIDE.get(sec, "")
        hint = MAJOR_IPC_HINT.get(code[:4], "")
        body = [f"🔎 IPC {code} 질의 결과\n"]
        if sec_txt: body.append(f"- {sec_txt}")
        if hint: body.append(f"- 대표 맥락: {hint}")
        body.append("- ‘IPC 분포’(워드/막대)에서 이 IPC의 상대적 비중을, ‘IPC SNA’에서 함께 자주 등장하는 IPC 연결을 확인하세요.")
        return "\n".join(body)

    # if intent in {"ipc_top","applicant_top","trend","keyword"}:
    #     return with_year_hint(ANSWERS[intent], slot)

    # return ANSWERS.get(intent, ANSWERS["unknown"])

    
    if intent == "ipc_top":       return with_year_hint(pick_random(R_IPC_TOP), slot)
    if intent == "applicant_top": return with_year_hint(pick_random(R_APPLICANT_TOP), slot)
    if intent == "trend":         return with_year_hint(pick_random(R_TREND), slot)
    if intent == "keyword":       return with_year_hint(pick_random(R_KEYWORD), slot)
    if intent == "sna":           return pick_random(R_SNA)
    if intent == "greet":         return pick_random(R_GREET)
    if intent == "help":          return pick_random(R_HELP)
    return pick_random(R_UNKNOWN)

# ---------------------- 라우트 ----------------------
@app.route("/health")
def health():
    return jsonify({"ok": True})

@app.route("/chat")
def chat():
    msg = (request.args.get("message") or "").strip()
    if not msg:
        return jsonify({"answer": pick_random(R_HELP), "intent": "help"})
    #    answer = ANSWERS["help"]
    #    return jsonify({"answer": answer, "answer_html": md_to_html(answer), "intent": "help"})
    
    intent, slot = pick_intent(msg)
    return jsonify({"answer": answer_for(intent, slot), "intent": intent})

    #answer = answer_for(intent, slot)
    # return jsonify({
    #     "answer": answer,                 # 원문(마크다운)
    #     "answer_html": md_to_html(answer),# 렌더링용 HTML
    #     "intent": intent
    # })


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8090"))
    # 외부에서 접속 가능하도록 0.0.0.0 로 바인딩
    app.run(host="0.0.0.0", port=port, debug=False)
