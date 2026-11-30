import fitz
import json
from pathlib import Path

PDF_PATH = Path("DB") / "Event Log Message Reference Guide for AOS-S Switch 16.11.pdf"
OUTPUT_JSON = Path("DB") / "aruba_events.json"

FIELDS = {"message", "platforms", "category", "severity", "description"}


def clean(s: str) -> str:
    return " ".join(s.replace("\u00a0", " ").split())


def parse():
    doc = fitz.open(PDF_PATH)
    events = {}

    current_event = None
    current_field = None

    for page in doc:
        lines = page.get_text("text").splitlines()

        for raw in lines:
            line = raw.strip()
            if not line:
                continue

            if line.startswith("Event ID:"):
                event_id = line.split("Event ID:")[1].split()[0]

                current_event = {
                    "event_id": event_id,
                    "message": "",
                    "platforms": "",
                    "category": "",
                    "severity": "",
                    "description": ""
                }
                events[event_id] = current_event
                current_field = None
                continue

            if not current_event:
                continue

            if line.startswith("Message"):
                current_field = "message"
                current_event["message"] += line.replace("Message", "", 1).strip()
                continue

            if line.startswith("Platforms"):
                current_field = "platforms"
                current_event["platforms"] += line.replace("Platforms", "", 1).strip()
                continue

            if line.startswith("Category"):
                current_field = "category"
                current_event["category"] += line.replace("Category", "", 1).strip()
                continue

            if line.startswith("Severity"):
                current_field = "severity"
                current_event["severity"] += line.replace("Severity", "", 1).strip()
                continue

            if line.startswith("Description"):
                current_field = "description"
                current_event["description"] += line.replace("Description", "", 1).strip()
                continue

            if current_field in FIELDS:
                current_event[current_field] += " " + line

    doc.close()

    for ev in events.values():
        for k in ev:
            ev[k] = clean(ev[k])

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)

    print(f" Подій: {len(events)}")


if __name__ == "__main__":
    parse()
