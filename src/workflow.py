"""Auditable role handoffs with deterministic numeric and approval controls."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

from .llm import OpenAIProvider, ProviderError

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "customer": "고객명은 무엇인가요? 가명으로 입력해도 됩니다.",
    "project": "어떤 용도의 시제품을 만들고자 하나요?",
    "quantity": "시제품은 몇 대가 필요한가요?",
    "budget_krw": "공급가 기준 예산은 얼마인가요?",
    "target_accuracy_cm": "목표 정확도는 몇 cm인가요?",
    "environment": "환경은 open_sky, mixed, indoor 중 어디에 해당하나요?",
    "interface": "연동 인터페이스는 UART 또는 USB 중 무엇인가요?",
    "delivery_weeks": "희망 납기는 몇 주인가요?",
}
ROLES = [("intake", "01_intake.md", "고객 요구 분석"),
         ("technical", "02_technical.md", "기술 솔루션 설계"),
         ("finance", "03_finance.md", "견적과 수익성 검토"),
         ("proposal", "04_proposal.md", "고객제안서 작성"),
         ("review", "05_review.md", "품질 검토")]


class ValidationError(ValueError):
    pass


def money(value: int) -> str:
    return f"{value:,}원"


def validate_request(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValidationError("고객 요청은 JSON 객체여야 합니다.")
    for key in ("quantity", "budget_krw", "delivery_weeks"):
        item = value.get(key)
        if item is not None and (type(item) is not int or item <= 0):
            raise ValidationError(f"{key}는 양의 정수여야 합니다.")
    if value.get("quantity", 1) is not None and value.get("quantity", 1) > 10000:
        raise ValidationError("교육용 시제품 수량은 10,000대 이하로 입력하세요.")
    accuracy = value.get("target_accuracy_cm")
    if accuracy is not None and (type(accuracy) not in (int, float) or accuracy <= 0 or accuracy != accuracy or accuracy == float("inf")):
        raise ValidationError("target_accuracy_cm는 유한한 양수여야 합니다.")
    for key in ("customer", "project", "notes"):
        if key in value and value[key] is not None and not isinstance(value[key], str):
            raise ValidationError(f"{key}는 문자열이어야 합니다.")
    if value.get("environment") is not None and value["environment"] not in ("open_sky", "mixed", "indoor"):
        raise ValidationError("environment 값은 open_sky, mixed, indoor 중 하나여야 합니다.")
    if value.get("interface") is not None and value["interface"] not in ("UART", "USB"):
        raise ValidationError("interface 값은 UART 또는 USB여야 합니다.")
    return deepcopy(value)


def intake_agent(request: dict) -> dict:
    missing = [key for key in REQUIRED if request.get(key) is None or (isinstance(request.get(key), str) and not request[key].strip())]
    return {
        "status": "blocked" if missing else "complete",
        "normalized_request": request,
        "missing_fields": missing,
        "questions": [REQUIRED[key] for key in missing],
        "evidence": [f"input.{key}" for key in REQUIRED if key not in missing],
        "notice": "정확도와 납기는 고객의 희망조건이며 공급자의 보장값이 아니다.",
    }


def technical_agent(intake: dict, catalog: dict) -> dict:
    if intake["status"] == "blocked":
        return {"status": "blocked", "reason": "필수 고객정보를 먼저 확인해야 합니다.", "items": [], "evidence": ["intake.missing_fields"]}
    request = intake["normalized_request"]
    if request["environment"] == "indoor":
        return {"status": "blocked", "reason": "이 가상 카탈로그의 GNSS 구성으로 실내 요구를 충족한다고 판단할 수 없습니다. 별도 기술검토가 필요합니다.", "items": [], "evidence": ["input.environment", "catalog.products"]}
    product_ids = ["DEMO-GNSS", "DEMO-ANT"]
    if request["environment"] == "mixed":
        product_ids.append("DEMO-IMU")
    products = {product["id"]: product for product in catalog["products"]}
    incompatible = [product_id for product_id in product_ids if products[product_id]["interfaces"] and request["interface"] not in products[product_id]["interfaces"]]
    if incompatible:
        return {"status": "blocked", "reason": "선택 인터페이스와 가상 구성요소가 맞지 않습니다: " + ", ".join(incompatible), "items": [], "evidence": ["input.interface", "catalog.products"]}
    questions = ["보정정보 수신 방식과 이용료를 확인해야 합니다.", "현장시험에서 목표 정확도와 가용성을 검증해야 합니다.", "실제 공급 가능 납기와 인증 요건을 담당자가 확인해야 합니다."]
    return {
        "status": "draft",
        "items": [{"product_id": product_id, "quantity": request["quantity"]} for product_id in product_ids],
        "service_ids": ["DEMO-INTEGRATION", "DEMO-FIELDTEST"],
        "target_accuracy_cm": request["target_accuracy_cm"],
        "performance_status": "unverified",
        "questions": questions,
        "evidence": ["input.environment", "input.interface", "input.quantity", "input.target_accuracy_cm"] + ["catalog.products." + item for item in product_ids],
        "notice": "구성 후보이며 2cm 등 특정 정확도를 보장하지 않는다. 보정정보 이용료와 추가 인증비는 견적 범위에서 제외했다.",
    }


def finance_agent(technical: dict, request: dict, catalog: dict) -> dict:
    if technical["status"] == "blocked":
        return {"status": "blocked", "reason": "검토 가능한 기술구성이 없어 견적 계산을 보류했습니다.", "lines": [], "evidence": ["technical.status"]}
    products = {item["id"]: item for item in catalog["products"]}
    services = {item["id"]: item for item in catalog["services"]}
    lines = []
    for item in technical["items"]:
        product = products[item["product_id"]]
        lines.append({"id": product["id"], "name": product["name"], "quantity": item["quantity"], "unit_price_krw": product["unit_price_krw"], "amount_krw": product["unit_price_krw"] * item["quantity"], "cost_krw": product["unit_cost_krw"] * item["quantity"]})
    for service_id in technical["service_ids"]:
        service = services[service_id]
        lines.append({"id": service_id, "name": service["name"], "quantity": 1, "unit_price_krw": service["price_krw"], "amount_krw": service["price_krw"], "cost_krw": service["cost_krw"]})
    subtotal = sum(line["amount_krw"] for line in lines)
    cost = sum(line["cost_krw"] for line in lines)
    budget_ok = subtotal <= request["budget_krw"]
    return {
        "status": "draft" if budget_ok else "needs_revision",
        "lines": lines,
        "subtotal_krw": subtotal,
        "total_krw": subtotal,
        "estimated_variable_cost_krw": cost,
        "contribution_krw": subtotal - cost,
        "contribution_margin_percent": round((subtotal - cost) * 100 / subtotal, 2),
        "budget_krw": request["budget_krw"],
        "budget_basis": "공급가 기준",
        "within_budget": budget_ok,
        "budget_gap_krw": max(0, subtotal - request["budget_krw"]),
        "evidence": ["technical.items", "catalog.products", "catalog.services", "input.budget_krw"],
        "notice": "세금과 배송비를 포함하지 않은 과제용 가상 금액이다. 고정비와 영업비는 기여이익에서 차감하지 않았다.",
    }


def proposal_agent(request: dict, intake: dict, technical: dict, finance: dict) -> dict:
    blocked = intake["status"] == "blocked" or technical["status"] == "blocked"
    return {
        "status": "blocked" if blocked else "draft",
        "customer": request.get("customer", "미입력"),
        "project": request.get("project", "미입력"),
        "scope": "가상 GNSS 구성요소와 시제품 통합 및 현장검증 지원",
        "quantity": request.get("quantity"),
        "quote_subtotal_krw": finance.get("subtotal_krw"),
        "quote_total_krw": finance.get("total_krw"),
        "exclusions": ["보정정보 서비스 이용료", "양산 및 인증 비용", "실제 현장 성능과 납기 확약"],
        "next_action": "누락정보 및 기술조건 확인 후 담당자의 검토와 승인을 요청한다.",
        "approval": "pending",
        "external_send": False,
        "evidence": ["intake.normalized_request", "technical.items", "technical.questions", "finance.lines"],
    }


def review_agent(intake: dict, technical: dict, finance: dict, proposal: dict) -> dict:
    checks = [
        {"name": "필수 입력 확보", "passed": not intake["missing_fields"]},
        {"name": "카탈로그 내 구성 후보 존재", "passed": technical["status"] != "blocked"},
        {"name": "공급가 예산 충족", "passed": finance.get("within_budget", False)},
        {"name": "금액 산술 일치", "passed": bool(finance.get("lines")) and sum(item["amount_krw"] for item in finance["lines"]) == finance.get("subtotal_krw") == finance.get("total_krw")},
        {"name": "사람 승인 대기", "passed": proposal["approval"] == "pending"},
        {"name": "외부발송 없음", "passed": proposal["external_send"] is False},
    ]
    passed = all(check["passed"] for check in checks)
    questions = intake["questions"] + technical.get("questions", [])
    if technical["status"] == "blocked":
        questions.append(technical["reason"])
    if finance.get("within_budget") is False:
        questions.append(f"공급가가 예산보다 {money(finance['budget_gap_krw'])} 높습니다. 수량이나 범위를 조정할지 확인해야 합니다.")
    return {
        "status": "ready_for_human_review" if passed else "needs_revision",
        "checks": checks,
        "human_approval": "pending",
        "performance_validation": "pending",
        "questions": questions,
        "evidence": ["intake", "technical", "finance", "proposal"],
        "notice": "자동검사는 입력 누락, 예산, 산술과 승인상태를 확인한다. 실제 제품 적합성과 AI 의견의 사실성은 담당자가 별도 검토한다.",
    }


def run_workflow(request: dict, catalog: dict, mode: str = "demo", provider=None) -> dict:
    request = validate_request(request)
    if catalog.get("fictional") is not True:
        raise ValidationError("교육용 가상 카탈로그만 사용할 수 있습니다.")
    if mode not in ("demo", "openai"):
        raise ValidationError("mode는 demo 또는 openai여야 합니다.")
    if mode == "openai" and provider is None:
        raise ValidationError("openai provider가 필요합니다.")
    state = {
        "schema_version": "1.0",
        "company": "SYNEREX AX Sales Lab",
        "mode": mode,
        "llm_called": False,
        "llm_call_count": 0,
        "fictional_data": True,
        "human_approval": "pending",
        "external_send": False,
        "input_sha256": hashlib.sha256(json.dumps(request, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        "input": request,
        "stages": {},
        "handoffs": [],
    }
    stages = state["stages"]
    halted_reason = None
    for index, (role, filename, title) in enumerate(ROLES):
        if role == "intake":
            result = intake_agent(request)
        elif role == "technical":
            result = technical_agent(stages["intake"], catalog)
        elif role == "finance":
            result = finance_agent(stages["technical"], request, catalog)
        elif role == "proposal":
            result = proposal_agent(request, stages["intake"], stages["technical"], stages["finance"])
        else:
            result = review_agent(stages["intake"], stages["technical"], stages["finance"], stages["proposal"])
        if result["status"] == "blocked" and halted_reason is None:
            halted_reason = role + " 단계가 blocked 상태이므로 이후 AI 호출을 보류했습니다."
        if mode == "openai" and halted_reason is not None:
            result["ai_status"] = "skipped"
            result["ai_skipped_reason"] = halted_reason
        elif mode == "openai":
            prompt_path = ROOT / "agents" / filename
            instructions = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else title
            result["ai_advice"] = provider.advise(role, instructions, {"input": request, "catalog": catalog, "previous_stages": deepcopy(stages), "verified_stage_result": deepcopy(result), "allowed_source_refs": result["evidence"]})
            allowed = set(result["evidence"])
            if any(ref not in allowed for ref in result["ai_advice"]["source_refs"]):
                raise ProviderError(f"{role} AI 응답에 제공하지 않은 근거 참조가 있습니다.")
            result["ai_status"] = "completed"
            state["llm_call_count"] += 1
            state["llm_called"] = True
        stages[role] = result
        state["handoffs"].append({"from": "customer" if index == 0 else ROLES[index - 1][0], "to": role, "status": result["status"], "artifact": filename, "evidence": result["evidence"]})
    state["status"] = "needs_information" if stages["intake"]["missing_fields"] else stages["review"]["status"]
    state["notice"] = "demo는 규칙 기반 오케스트레이션 시연이며 실제 AI를 호출하지 않는다." if mode == "demo" else f"openai 모드에서 역할별 API를 {state['llm_call_count']}회 호출했다. blocked 발생 시 해당 단계부터 AI 호출을 보류하고 상태 문서만 생성한다. 수치와 승인 통제는 코드가 결정하며 AI 의견은 검토 대상이다."
    return state


def clean(value: object) -> str:
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def bullets(items: list) -> str:
    return "\n".join("- " + clean(item) for item in items) if items else "- 없음"


def report_header(title: str, state: dict) -> str:
    return f"# {title}\n\n> 교육용 가상 데이터. 실제 제품, 가격, 성능 또는 계약을 나타내지 않는다.\n\n실행 모드: `{state['mode']}`. {state['notice']}\n\n"


def render_reports(state: dict) -> dict[str, str]:
    stages = state["stages"]
    intake, technical, finance, proposal, review = [stages[role] for role, _, _ in ROLES]
    summary = report_header("SYNEREX AX Sales Lab 실행 요약", state)
    summary += f"현재 상태: **{state['status']}**  \n사람 최종승인: **pending**  \n외부 발송: **수행하지 않음**\n\n"
    summary += "고객: " + clean(state["input"].get("customer", "미입력")) + "\n\n"
    if finance.get("subtotal_krw") is not None:
        summary += f"견적 공급가 합계 **{money(finance['subtotal_krw'])}**. 세금과 배송비를 포함하지 않은 과제용 가상 금액이다.\n\n"
        summary += f"가정 변동원가 {money(finance['estimated_variable_cost_krw'])}, 기여이익 {money(finance['contribution_krw'])} ({finance['contribution_margin_percent']}%). 고정비와 영업비 차감 전 금액이다.\n\n"
    summary += "## 생성 문서\n\n" + "\n".join(f"- [{title}]({filename})" for _, filename, title in ROLES) + "\n- [단계별 전달 데이터](workflow.json)\n\n"
    summary += "## 담당자가 확인할 사항\n\n" + bullets(review["questions"]) + "\n"
    reports = {"00_summary.md": summary}
    for role, filename, title in ROLES:
        data = stages[role]
        body = report_header(title, state) + f"단계 상태: `{data['status']}`\n\n"
        if role == "intake":
            body += "## 확인한 요구\n\n| 항목 | 값 |\n| --- | --- |\n" + "\n".join(f"| {key} | {clean(value)} |" for key, value in data["normalized_request"].items()) + "\n\n## 추가 확인질문\n\n" + bullets(data["questions"]) + "\n"
        elif role == "technical":
            if data["status"] == "blocked":
                body += data["reason"] + "\n"
            else:
                body += "## 구성 후보\n\n| 가상 구성요소 | 수량 |\n| --- | ---: |\n" + "\n".join(f"| {item['product_id']} | {item['quantity']} |" for item in data["items"]) + "\n\n" + data["notice"] + "\n\n## 기술 확인질문\n\n" + bullets(data["questions"]) + "\n"
        elif role == "finance":
            if data["status"] == "blocked":
                body += data["reason"] + "\n"
            else:
                body += "## 교육용 견적\n\n| 항목 | 수량 | 단가 | 금액 |\n| --- | ---: | ---: | ---: |\n" + "\n".join(f"| {line['name']} ({line['id']}) | {line['quantity']} | {money(line['unit_price_krw'])} | {money(line['amount_krw'])} |" for line in data["lines"]) + "\n\n"
                body += f"공급가 = 각 품목의 수량 × 단가 합계 = **{money(data['subtotal_krw'])}**\n\n공급가 기준 예산 {money(data['budget_krw'])}. 예산 충족: **{'충족' if data['within_budget'] else '초과'}**. 초과액 {money(data['budget_gap_krw'])}.\n\n기여이익 = 공급가 {money(data['subtotal_krw'])} − 가정 변동원가 {money(data['estimated_variable_cost_krw'])} = **{money(data['contribution_krw'])}** ({data['contribution_margin_percent']}%).\n\n" + data["notice"] + "\n"
        elif role == "proposal":
            body += f"## {clean(data['customer'])} 제안 초안\n\n요청: {clean(data['project'])}\n\n"
            if data["status"] == "blocked":
                body += "필수정보 또는 기술조건 확인이 필요하여 구체 견적 제안을 보류한다.\n\n"
            else:
                body += f"시제품 {data['quantity']}대에 대한 {data['scope']}을 검토한다. 공급가 초안은 {money(data['quote_subtotal_krw'])}이다. 최종 성능과 납기는 현장시험 및 담당자 확인 후 결정한다.\n\n"
            body += "## 견적 범위에서 제외한 항목\n\n" + bullets(data["exclusions"]) + "\n\n" + data["next_action"] + "\n\n승인상태: **pending**. 이 문서는 고객에게 발송하지 않았다.\n"
        else:
            body += "## 자동검사\n\n| 검사 | 결과 |\n| --- | --- |\n" + "\n".join(f"| {check['name']} | {'통과' if check['passed'] else '확인 필요'} |" for check in data["checks"]) + "\n\n" + data["notice"] + "\n\n## 사람 승인\n\n최종승인: **pending**. 기술 적합성, 보정정보 이용조건, 가격, 예산과 실제 납기를 확인한 담당자가 승인한다. 이 프로토타입은 승인하거나 발송하는 기능을 제공하지 않는다.\n"
        body += "\n## 근거 참조\n\n" + bullets(data["evidence"]) + "\n"
        if data.get("ai_status") == "skipped":
            body += "\n## AI 호출 보류\n\n" + data["ai_skipped_reason"] + "\n"
        if "ai_advice" in data:
            advice = data["ai_advice"]
            body += "\n## AI 보조 의견\n\n" + clean(advice["summary"]) + "\n\n" + bullets(advice["findings"]) + "\n\n### AI 확인질문\n\n" + bullets(advice["questions"]) + "\n\nAI 의견은 검토 대상이며 위의 코드 계산값과 승인 상태를 변경하지 않는다.\n"
        reports[filename] = body
    return reports


def write_results(state: dict, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name, content in render_reports(state).items():
        (output / name).write_text(content, encoding="utf-8")
    (output / "workflow.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SYNEREX AX Sales Lab 교육용 프로토타입")
    parser.add_argument("--input", type=Path, default=ROOT / "examples/customer_request.json")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--mode", choices=("demo", "openai"), default="demo")
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL", ""))
    args = parser.parse_args(argv)
    output = args.output or ROOT / "outputs" / ("demo" if args.mode == "demo" else "live")
    try:
        request = json.loads(args.input.read_text(encoding="utf-8-sig"))
        catalog = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))
        provider = OpenAIProvider(args.model) if args.mode == "openai" else None
        state = run_workflow(request, catalog, args.mode, provider)
        write_results(state, output)
    except (OSError, ValueError, ProviderError) as exc:
        print("실행 실패: " + str(exc), file=sys.stderr)
        return 1
    print(f"완료: mode={args.mode}, status={state['status']}, human_approval=pending")
    print("결과: " + str(output.resolve() / "00_summary.md"))
    if args.mode == "demo":
        print("demo는 규칙 기반 시연이며 실제 AI/API를 호출하지 않았습니다.")
    return 0
