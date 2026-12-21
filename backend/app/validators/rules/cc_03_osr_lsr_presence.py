from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Перекрестные проверки"
GROUP = "Проверка наличия ЛСР (по номерам), указанных в ОСР"


@register_rule(
    code="CC-03-01",
    name="Проверка наличия ЛСР, указанного в ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_lsr_from_osr_in_package(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что все ЛСР, перечисленные внутри ОСР, присутствуют в проверяемом пакете."""
    issues: List[AuditIssue] = []
    osr_list = package.get("ОСР", [])
    lsr_list = package.get("ЛСР", [])
    if not osr_list:
        return issues

    lsr_nums = {lsr["short_num"] for lsr in lsr_list if lsr.get("short_num")}

    for osr in osr_list:
        for item in osr.get("items", []):
            s_num = item.get("short_num", "")
            if s_num and s_num not in lsr_nums:
                issues.append(
                    AuditIssue(
                        rule_code="CC-03-01",
                        filename=osr["filename"],
                        stage=STAGE,
                        doc_type="ОСР",
                        smeta_num=osr["full_num"],
                        position=str(item.get("num", "")),
                        check_name=GROUP,
                        description=f"ЛСР ({s_num}), указанный в ОСР ({osr['full_num']}), отсутствует в проверяемом пакете сметной документации",
                        expected=s_num,
                        actual="-",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CC-03-02",
    name="Проверка наличия повторяющихся ЛСР, указанного в ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_duplicate_lsr_in_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет отсутствие дублирования одних и тех же ЛСР внутри одного ОСР."""
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР", []):
        seen = {}
        for item in osr.get("items", []):
            s_num = item.get("short_num", "")
            if not s_num:
                continue
            if s_num in seen:
                issues.append(
                    AuditIssue(
                        rule_code="CC-03-02",
                        filename=osr["filename"],
                        stage=STAGE,
                        doc_type="ОСР",
                        smeta_num=osr["full_num"],
                        position=str(item.get("num", "")),
                        check_name=GROUP,
                        description=f"В ОСР ({osr['full_num']}) повторно указан ЛСР ({s_num}) (ранее в позиции {seen[s_num]})",
                        expected="Уникальный номер ЛСР",
                        actual=s_num,
                        severity="Ошибка",
                    )
                )
            else:
                seen[s_num] = str(item.get("num", ""))
    return issues
