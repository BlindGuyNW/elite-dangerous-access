"""Build-specific evidence inventory; fixture checks cannot certify game support."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .trace import FileLease, SOURCES, replay

DEFAULT_FEATURES = {
    "launcher": "런처·제품 선택·시작·종료",
    "main_menu": "메인 메뉴·선택·재진입",
    "settings": "설정·키 바인딩·대화상자",
    "training": "훈련 선택·시작·완료",
    "ship_status": "함선 상태·연료·전력·경고",
    "cockpit_panels": "조종석 패널·연락처·표적",
    "navigation_maps": "은하·항성계 지도·경로",
    "flight": "이륙·일반 비행·초광속·점프",
    "docking": "접근·도킹·착륙·이탈",
    "station_services": "정거장 서비스·선택·값",
    "trade": "시장·화물·거래",
    "missions": "미션·진행·완료",
    "outfitting": "장비·함선·엔지니어링",
    "combat": "전투·화력 그룹·위험",
    "mining": "채굴·정제·수집",
    "exploration": "스캔·탐사·생물 조사",
    "srv": "SRV 상태·주행·상호작용",
    "on_foot": "보유 도보 콘텐츠·HUD·상호작용",
    "social_reading": "소셜 화면 읽기",
}
EVIDENCE_TYPES = frozenset({"static", "automated", "runtime", "user_acceptance"})
OUTCOMES = frozenset({"pass", "fail", "unknown"})


class CoverageStore:
    def __init__(self, path: str | Path, build_id: str):
        if not isinstance(build_id, str) or not build_id.strip():
            raise ValueError("build_id is required")
        self.path = Path(path)
        self.build_id = build_id

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema": 1, "builds": {}}
        value = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("schema") != 1 or not isinstance(value.get("builds"), dict):
            raise ValueError("Invalid coverage inventory")
        return value

    def record(self, feature_id: str, *, source: str, evidence_type: str, outcome: str,
               evidence: str | Path, session_id: str | None = None,
               user_confirmed: bool = False, note: str = "") -> dict[str, Any]:
        if feature_id not in DEFAULT_FEATURES:
            raise ValueError("Unknown feature family")
        if source not in SOURCES or evidence_type not in EVIDENCE_TYPES or outcome not in OUTCOMES:
            raise ValueError("Invalid coverage evidence type")
        if evidence_type in {"runtime", "user_acceptance"} and source not in {"journal", "status", "native"}:
            raise ValueError("Visual, synthetic, and operational records are not product runtime evidence")
        if evidence_type == "user_acceptance" and (not user_confirmed or not note.strip()):
            raise ValueError("User acceptance needs an explicit user report")
        if user_confirmed and evidence_type != "user_acceptance":
            raise ValueError("User confirmation belongs only to user acceptance")
        evidence_path = Path(evidence).resolve()
        if not evidence_path.is_file():
            raise ValueError("Evidence file does not exist")
        verified_session = None
        if evidence_type in {"runtime", "user_acceptance"}:
            if not session_id:
                raise ValueError("Runtime evidence requires a session")
            trace = replay(evidence_path, strict=True)
            if (trace.build_id, trace.session_id) != (self.build_id, session_id):
                raise ValueError("Evidence belongs to another build or session")
            if not any(record["source"] == source for record in trace.records):
                raise ValueError("Evidence does not contain the claimed source")
            verified_session = session_id
        record = {"source": source, "evidence_type": evidence_type, "outcome": outcome,
                  "evidence": str(evidence_path), "session_id": verified_session,
                  "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
                  "user_confirmed": user_confirmed, "note": note,
                  "recorded_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with FileLease(self.path.with_suffix(self.path.suffix + ".lock")):
            data = self._load()
            build = data["builds"].setdefault(self.build_id, {})
            records = build.setdefault(feature_id, [])
            # Do not make repeated unchanged verification look like added coverage.
            fingerprint = {key: value for key, value in record.items() if key != "recorded_at"}
            for previous in records:
                if {key: value for key, value in previous.items() if key != "recorded_at"} == fingerprint:
                    return previous
            records.append(record)
            temporary = self.path.with_name(self.path.name + ".tmp")
            with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        return record

    def report(self) -> dict[str, Any]:
        data = self._load()
        build = data["builds"].get(self.build_id, {})
        families = []
        for feature_id, description in DEFAULT_FEATURES.items():
            records = build.get(feature_id, [])
            checked = []
            for record in records:
                checked_record = dict(record)
                try:
                    digest = hashlib.sha256(Path(record["evidence"]).read_bytes()).hexdigest()
                    checked_record["evidence_intact"] = digest == record.get("sha256")
                except OSError:
                    checked_record["evidence_intact"] = False
                if not checked_record["evidence_intact"]:
                    checked_record["outcome"] = "stale"
                checked.append(checked_record)
            latest = {kind: next((r for r in reversed(checked) if r["evidence_type"] == kind), None)
                      for kind in EVIDENCE_TYPES}
            runtime = latest["runtime"]
            user = latest["user_acceptance"]
            # A later failure invalidates an earlier acceptance without erasing history.
            last_failure = max((r["recorded_at"] for r in records if r["outcome"] == "fail"), default="")
            accepted = bool(runtime and runtime["outcome"] == "pass" and user and
                            user["outcome"] == "pass" and user["user_confirmed"] and
                            user["recorded_at"] >= runtime["recorded_at"] and user["recorded_at"] >= last_failure)
            families.append({"feature_id": feature_id, "description": description,
                             "static": latest["static"]["outcome"] if latest["static"] else "unknown",
                             "automated": latest["automated"]["outcome"] if latest["automated"] else "unknown",
                             "runtime": runtime["outcome"] if runtime else "unknown",
                             "user_acceptance": user["outcome"] if user else "unknown",
                             "accepted": accepted, "evidence_count": len(records), "evidence": checked})
        return {"schema": 1, "build_id": self.build_id,
                "inventory_scope": "Initial screen/action families; ownership and completeness require runtime inventory",
                "family_count": len(families), "accepted_count": sum(row["accepted"] for row in families),
                "whole_game_complete": False, "families": families}
