#!/usr/bin/env python3
"""Non-mutating multi-day acceptance test for the daily-news pipeline."""

from __future__ import annotations

import html
import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "data" / "daily-news" / "fixtures"
VALIDATOR = ROOT / "scripts" / "validate_daily_news.py"
RENDERER = ROOT / "scripts" / "publish_daily_news.py"
STATE_TOOL = ROOT / "scripts" / "daily_news_state.py"


def run(*args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, text=True, capture_output=True)
    if result.returncode != expect:
        raise SystemExit(f"expected exit {expect}, got {result.returncode}: {' '.join(args)}\n{result.stdout}\n{result.stderr}")
    return result


def main() -> None:
    with tempfile.TemporaryDirectory() as temp:
        temp_path = Path(temp)
        state = temp_path / "state.json"
        state.write_text(json.dumps({"story_ledger": {}}))
        for fixture in ("2026-09-01.json", "2026-09-02.json"):
            record = FIXTURES / fixture
            run(sys.executable, str(VALIDATOR), str(record), "--state", str(state))
            payload = json.loads(record.read_text())
            prior = json.loads(state.read_text())
            prior["story_ledger"].update({story["id"]: {"last_published": payload["date"]} for story in payload["stories"]})
            state.write_text(json.dumps(prior))
            run(sys.executable, str(RENDERER), str(record), "--output-dir", str(temp_path / "pages"))
            run(
                sys.executable,
                str(STATE_TOOL),
                "stage",
                "--state",
                str(state),
                "--date",
                payload["date"],
                "--item-id",
                f"itm_{payload['date']}",
                "--url",
                f"https://amir-reza-azimi.github.io/matter-summaries/daily-news/{payload['date']}-daily-brief.html",
            )
            run(sys.executable, str(STATE_TOOL), "promote", "--state", str(state), "--record", str(record))
        run(sys.executable, str(VALIDATOR), str(FIXTURES / "invalid-uncorroborated-major.json"), expect=1)
        translated = json.loads((FIXTURES / "2026-09-01.json").read_text())
        translated["stories"][0]["sources"] = [{
            "publisher": "RBB", "url": "https://www.rbb24.de/politik/example.html",
            "tier": "public-service", "independent_group": "RBB", "language": "de",
        }]
        translated["stories"][1]["sources"][0].update(
            language="de", url="https://www.destatis.de/DE/example",
        )
        translated_record = temp_path / "translated-german-sources.json"
        translated_record.write_text(json.dumps(translated))
        run(sys.executable, str(VALIDATOR), str(translated_record))
        translated_pages = temp_path / "translated-pages"
        run(sys.executable, str(RENDERER), str(translated_record), "--output-dir", str(translated_pages))
        translated_page = (translated_pages / "2026-09-01-daily-brief.html").read_text()
        if '<html lang="en">' not in translated_page:
            raise SystemExit("the brief must remain English when its sources are German")
        for story in translated["stories"][:2]:
            if any(html.escape(story[field], quote=True) not in translated_page for field in ("title", "summary")):
                raise SystemExit("English headlines and summaries must survive rendering")
            for source in story["sources"]:
                if html.escape(source["url"], quote=True) not in translated_page:
                    raise SystemExit("rendering must retain original source links")
        for language in (None, "fr", {"locale": "de"}):
            invalid = json.loads(translated_record.read_text())
            if language is None:
                invalid["stories"][0]["sources"][0].pop("language")
            else:
                invalid["stories"][0]["sources"][0]["language"] = language
            invalid_record = temp_path / "invalid-source-language.json"
            invalid_record.write_text(json.dumps(invalid))
            language_failure = run(sys.executable, str(VALIDATOR), str(invalid_record), expect=1)
            if "language 'en' or 'de'" not in language_failure.stdout:
                raise SystemExit("sources must fail closed without a supported language declaration")
        unapproved = json.loads(translated_record.read_text())
        unapproved["stories"][0]["sources"][0]["url"] = "https://example.net/local-news"
        unapproved_record = temp_path / "invalid-unapproved-german-source.json"
        unapproved_record.write_text(json.dumps(unapproved))
        source_failure = run(sys.executable, str(VALIDATOR), str(unapproved_record), expect=1)
        if "not in the approved policy" not in source_failure.stdout:
            raise SystemExit("German sources must still satisfy the publisher policy")
        pages = sorted((temp_path / "pages").glob("*.html"))
        if [page.name for page in pages] != ["2026-09-01-daily-brief.html", "2026-09-02-daily-brief.html"]:
            raise SystemExit("daily pages were not immutable date-based outputs")
        final_state = json.loads(state.read_text())
        if final_state["current"]["date"] != "2026-09-02" or final_state["pending"] is not None:
            raise SystemExit("replacement state did not promote the latest verified item")
    print("daily-news dry-run: 2 consecutive briefs and translated German-source brief rendered; uncorroborated majors, unsupported languages and unapproved sources rejected")


if __name__ == "__main__":
    main()
