from typing import List
from app.validators.engine import register_rule, AuditIssue


@register_rule(
    code="CC-02-01",
    name="Проверка наличия ССРСС",
    stage="Перекрестные проверки",
    group="Проверка наличия ССРСС",
)
def check_ssrss_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет наличие в пакете ССРСС в текущем и базисном уровнях цен."""
    issues: List[AuditIssue] = []
    ssrss_list = package.get("ССРСС", [])

    has_current = any(s.get("price_level") == "current" for s in ssrss_list)
    has_base = any(s.get("price_level") == "base" for s in ssrss_list)

    if not has_current:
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

    if not has_base:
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
