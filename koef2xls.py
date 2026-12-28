import json
import pandas as pd

with open("fsnb_coef_2_full.json", "r", encoding="utf-8") as f:
    payload = json.load(f)

rows = payload.get("rows", [])
max_depth = max((len(r.get("path", [])) for r in rows), default=0)

records = []
for r in rows:
    path = r.get("path", [])
    levels = {f"Уровень {i + 1}": (path[i] if i < len(path) else "") for i in range(max_depth)}
    records.append({
        **levels,
        "Полный путь": " / ".join(path),
        "ID узла": r.get("node_id"),
        "ID строки": r.get("id"),
        "Префикс": r.get("prefix"),
        "Код": r.get("code"),
        "Основание (приказ)": r.get("decreeuse"),
        "Действует с": r.get("startuse"),
        "Наименование": r.get("name"),
        "Область применения": r.get("target"),
        "ОТ": r.get("worker"),
        "ЗТ": r.get("labor_costs"),
        "ЭМ": r.get("machine"),
        "ОТМ": r.get("machinist"),
        "ЗТМ": r.get("machinist_labor_costs"),
        "МАТ": r.get("material"),
        "Примечание": r.get("comment"),
    })

df = pd.DataFrame(records)
df.to_excel("fsnb_coef_2_full.xlsx", sheet_name="Коэффициенты ФСНБ", index=False)
print(f"Готово! В Excel выгружено {len(df)} коэффициентов.")
