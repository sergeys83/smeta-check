from typing import List
from app.validators.engine import register_rule, AuditIssue


@register_rule(
    code="CC-02-01",
    name="Наличие в пакете ССРСС в текущем (и базисном для БИМ) уровне цен",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group="Комплектность ССРСС (текущий/базисный уровень) и реквизиты утверждения",
)
def check_ssrss_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    ssrss_list = package.get("ССРСС", [])
    osr_list = package.get("ОСР", [])
    lsr_list = package.get("ЛСР", [])

    if not ssrss_list and not osr_list and len(lsr_list) <= 1:
        return issues

    is_rim_package = bool(lsr_list) and all(
        str(lsr.get("method") or "").upper() == "РИМ" for lsr in lsr_list
    )

    if not any(s.get("price_level") == "current" for s in ssrss_list):
        issues.append(
            AuditIssue(
                rule_code="CC-02-01",
                check_name="Наличие в пакете ССРСС в текущем (и базисном для БИМ) уровне цен",
                description="В проверяемом пакете сметной документации отсутствует ССРСС в текущем уровне цен",
                expected="-",
                actual="-",
                severity="Ошибка",
            )
        )

    if not is_rim_package and not any(s.get("price_level") == "base" for s in ssrss_list):
        issues.append(
            AuditIssue(
                rule_code="CC-02-01",
                check_name="Наличие в пакете ССРСС в текущем (и базисном для БИМ) уровне цен",
                description="В проверяемом пакете сметной документации отсутствует ССРСС в базисном уровне цен",
                expected="-",
                actual="-",
                severity="Ошибка",
            )
        )

    return issues

@register_rule(
    code="CC-02-02",
    name="Заполнение дат составления/утверждения и блока подписей в ССРСС",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group="Комплектность ССРСС (текущий/базисный уровень) и реквизиты утверждения",
)
def check_ssrss_signatures_and_dates(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ssr in package.get("ССРСС", []):
        ssr_meta = ssr.get("ssr") or {}
        fn = ssr.get("filename", "")
        smeta_num = ssr.get("full_num", "")

        if not ssr_meta.get("created") or not ssr_meta.get("approved"):
            issues.append(
                AuditIssue(
                    rule_code="CC-02-02",
                    stage="Этап 3. Междокументный аудит сметного пакета",
                    group="Комплектность ССРСС (текущий/базисный уровень) и реквизиты утверждения",
                    filename=fn,
                    doc_type="ССРСС",
                    smeta_num=smeta_num,
                    check_name="Заполнение дат составления/утверждения и блока подписей в ССРСС",
                    description="В ССРСС не заполнена дата составления (Created) или дата утверждения (Approved).",
                    expected="Заполненные даты Created и Approved",
                    actual=f"Created={ssr_meta.get('created') or '-'}, Approved={ssr_meta.get('approved') or '-'}",
                    severity="Замечание",
                )
            )

        sigs = ssr_meta.get("signatures") or []
        if len(sigs) < 2:
            issues.append(
                AuditIssue(
                    rule_code="CC-02-02",
                    stage="Этап 3. Междокументный аудит сметного пакета",
                    group="Комплектность ССРСС (текущий/базисный уровень) и реквизиты утверждения",
                    filename=fn,
                    doc_type="ССРСС",
                    smeta_num=smeta_num,
                    check_name="Заполнение дат составления/утверждения и блока подписей в ССРСС",
                    description="В ССРСС отсутствуют обязательные подписи составителя и проверяющего (блок Signatures).",
                    expected="Не менее 2 подписей (Составил, Проверил)",
                    actual=f"Заполнено подписей: {len(sigs)}",
                    severity="Замечание",
                )
            )
    return issues

