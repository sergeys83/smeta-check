from typing import List
from app.validators.engine import register_rule, AuditIssue


@register_rule(
    code="CC-02-01",
    name="Проверка наличия ССРСС",
    stage="Перекрестные проверки",
    group="Проверка наличия ССРСС",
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
                check_name="Проверка наличия ССРСС",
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
                check_name="Проверка наличия ССРСС",
                description="В проверяемом пакете сметной документации отсутствует ССРСС в базисном уровне цен",
                expected="-",
                actual="-",
                severity="Ошибка",
            )
        )

    return issues


