"""Build browser-ready data and evidence from the original Python simulator."""

import json
from pathlib import Path
import sys


WEB_DEMO = Path(__file__).resolve().parent
sys.path.insert(0, str(WEB_DEMO.parent / "app"))

from microgrid import LABELS, SCENARIOS, describe, scenario_data


def main():
    cases = {}
    for scenario_id in SCENARIOS:
        scenario = scenario_data(scenario_id)
        answers = {}
        for intent, label in LABELS.items():
            summary, details, evidence = describe(scenario, intent)
            answers[intent] = {
                "intent_label": label,
                "summary": summary,
                "details": details,
                "evidence": evidence,
            }
        cases[scenario_id] = {"scenario": scenario, "answers": answers}

    contents = json.dumps(cases, ensure_ascii=False, separators=(",", ":"))
    (WEB_DEMO / "demo-data.js").write_text(
        "// Generated from app/microgrid.py by generate_demo_data.py.\n"
        + f"export const cases = {contents};\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
