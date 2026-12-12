# EliteDangerousAccess

> **언어 / Language:** [English (README.md)](README.md) | 한국어 (README-kr.md)

**EliteDangerousAccess**는 **Elite Dangerous** (Windows x64 Live 4.x)를 NVDA 음성·점자 출력(Prism)과 3D 공간 HRTF 오디오(Synthizer)만으로 직접 탐색·비행·도킹·거래·미션·전투·비상 대응까지 수행할 수 있게 만드는 접근성 모드입니다.

모든 안내는 공식 파일(`Journal.*.log`, `Status.json`, `Cargo.json`, `NavRoute.json`, `ModulesInfo.json`)과 순수 읽기 전용 프로세스 메모리 검사(Scaleform AS3 UI 및 네이티브 3D 텔레메트리)에만 근거합니다. DLL 인젝션, 후킹, 게임 메모리 쓰기, 자동 조종 봇, OCR·시각 분류기는 전혀 사용하지 않습니다.

---

## 문서 안내

이 저장소의 모든 프로젝트 문서는 영어 기본 문서와 한국어 문서(`-kr.md`) 한 쌍으로 관리합니다.

1. **플레이어 튜토리얼:** [tutorial-kr.md (KR)](tutorial-kr.md) | [tutorial.md (EN)](tutorial.md) — 솔로 모드 초보자 성계에서 바로 익히는 키보드 배치, 실전 미션 단계, 비상 대처 안내서.
2. **로드맵 및 예정 기능:** [docs/ROADMAP-kr.md (KR)](docs/ROADMAP-kr.md) | [docs/ROADMAP.md (EN)](docs/ROADMAP.md) — 현재 구현 완료 기능, 개발 중 및 추가 예정 기능(별도 브랜치의 Odyssey 도보 포함), 중장기 계획.
3. **알려진 이슈 및 제한 사항:** [docs/KNOWN-ISSUES-kr.md (KR)](docs/KNOWN-ISSUES-kr.md) | [docs/KNOWN-ISSUES.md (EN)](docs/KNOWN-ISSUES.md) — 현재 한계, 게임 패치 시 안전 차단(fail-closed) 동작, 실사용 우회 방법.
4. **개발자 가이드:** [developer-guide-kr.md (KR)](developer-guide-kr.md) | [developer-guide.md (EN)](developer-guide.md) — 시스템 아키텍처, 로컬 빌드·오프라인 테스트, 빌드 오프셋 테이블 갱신 안내.
5. **에이전트 및 기여 지침:** [AGENTS-kr.md (KR)](AGENTS-kr.md) | [AGENTS.md (EN)](AGENTS.md) — 설계 원칙, 읽기 전용 안전 경계, 이슈/PR 템플릿, 한/영 문서 동기화 규칙.
6. **코드 품질 기준:** [CODE-QA-kr.md (KR)](CODE-QA-kr.md) | [CODE-QA.md (EN)](CODE-QA.md) — 검증 계층, PR 통과 게이트, 회귀 테스트 기준.
7. **변경 이력:** [CHANGELOG-kr.md (KR)](CHANGELOG-kr.md) | [CHANGELOG.md (EN)](CHANGELOG.md) — 릴리스 기록 및 주요 마일스톤.

---

## 현재 지원 기능 (`main` 기준)

Live 4.x 함선 플레이(Odyssey 4.5 / `Law & Disorder`, 빌드 `acfbf3b2...` 포함) 기준으로 검증되어 있습니다. Odyssey 도보(On-Foot) 접근성은 별도 브랜치에서 개발 중이며 아직 `main`에 병합되지 않았습니다.

1. **저지연 전체 메뉴 및 조종석 UI 읽기 (`native/scaleform/`, `native/ui_root/`):**
   - O(1) `FocusManager` 조회, 단일 읽기 전용 `UIRootHub`, 재귀적 안전 차단 Frontier 현지화 토큰 해석(multi-OVL), 게임 원본 문구 1:1 보존을 제공합니다.
   - 메인 메뉴, 옵션(키 지정 모달 포함), 신규 사령관·아바타 편집기, 조종석 외부·내부·통신·역할 패널, 정거장 서비스(`Mission Board`, `Commodities Market`, `Outfitting`, `Shipyard`, `Contacts`, `Livery`, `Codex`), 은하·성계 지도(`Search`, `Plot Route`, `Map Mode`, 3D 성계 카드), 함선 파괴 재배치(Redeploy) 화면을 지원합니다.
2. **통합 네이티브 텔레메트리 및 공식 데이터 복원력 (`native/ship_state/`, `native/data_flow/`):**
   - 상시 1-hop RAM 리더(`ShipStateHub`, `DataFlowHub`, `DataStore`, `StatusManager`)와 UTC 시계 오차 보정 및 복원력이 적용된 공식 `Journal` / `Status.json` / `Cargo.json` / `NavRoute.json` / `ModulesInfo.json` 수집 계층을 결합합니다.
3. **향상된 3D 공간 오디오 및 비행 코칭 (`src/elite_access/enhanced_beacon/`):**
   - 공유 Synthizer HRTF 엔진으로 3D 나침반·화물 스쿠프·장애물/위험 천체 사운드스케이프 비콘(실시간 3D 레이더·센서 추적 연동), 슈퍼크루즈 7초 ETA 감속 코칭, `SAFE DISENGAGE READY` 알림, 도약 후 항성 자동 회피, 행성 궤도 크루즈·글라이드·GPWS·수평 유도음, 수동 도킹 패드 정렬(`왼쪽 Alt + L`), 순수 비행축 OS 키 반복 억제를 제공합니다.
4. **순수 수동 오디오 전투 및 생존 경보 (Phase 2A):**
   - 상승·수평·하강 2음 음정 `1 kHz` 스테레오 오디오 조준선, 사격 원뿔 연속 락온 톤, 외부 교체 가능 WAV 효과음 뱅크(`ELITE_ACCESS_COMBAT_SFX_DIR`), 3D 적대 함선 사운드스케이프, `SensorSystem` 실거리(m) 접촉 추적, 결정적 항법/전투 분리 아비터, 장착 모듈 확인 기반 생존·표적 알림 및 동적 활성 키바인딩 안내, `PROX` 장애물 회피, 실수 `Tab` 부스트 방지 가드를 제공합니다.
5. **`/` 모달 대시보드, 키보드 전용 프리셋, 게임 무중단 실행기:**
   - 바로 읽기 단축키와 22개 함선 시스템 제어를 제공하는 `/` 모달 대시보드, NVDA `Insert`·넘패드 충돌 제거·마우스 드리프트 차단·`EjectAllCargo` 해제를 적용한 `EliteAccessKeyboard` v2 프리셋, 읽기 전용으로 붙어 게임을 절대 종료하지 않으며 Odyssey 보유 시 Frontier 런처를 Live Horizons로 자동 전환해 주는 창 전용 `wxPython` 실행기(`EliteDangerousAccess.bat`), Windows 언어 기반 한/영 자동 전환을 지원합니다.

---

## 빠른 시작

### 방법 1: 포터블 릴리스 실행 (플레이어 권장)
Python, `uv`, Git, Visual Studio 설치가 전혀 필요하지 않습니다.

1. [GitHub Releases](https://github.com/sheldon-im/elite-dangerous-access/releases)에서 `EliteDangerousAccess-v<버전>-win64-portable.zip`을 내려받습니다.
2. Windows 10/11 x64의 원하는 폴더에 압축을 풉니다.
3. NVDA를 실행한 상태에서 `EliteDangerousAccess.bat`를 실행합니다.

### 방법 2: 소스에서 직접 빌드 및 실행
#### 필수 요구 사항
- Windows 10/11 x64
- `uv`로 관리되는 Python 3.11
- Visual Studio C++ x64 Build Tools (또는 `cl.exe`가 활성화된 x64 빌드 환경)
- NVDA (실게임 음성·점자 출력용)

#### 설치 및 실행
저장소 루트에서 PowerShell로 실행합니다.

```powershell
# 1. Python 3.11 가상환경 동기화
uv sync --python 3.11

# 2. 순수 읽기 전용 네이티브 헬퍼 빌드
./native/build.ps1 -Test
./runner/build.ps1

# 3. 창 전용 접근성 실행기 시작 (실행 중인 Elite Dangerous에 자동 연결)
./EliteDangerousAccess.bat
```

로컬에서 GitHub Actions와 동일한 포터블 ZIP을 빌드하려면:

```powershell
./scripts/build_portable.ps1
```

CLI 실행 방식:

```powershell
uv run python access.py start
uv run python access.py status
uv run python access.py stop
```

`Ctrl+Alt+F12`, `access.py stop`, 또는 실행기 창 닫기(`Alt+F4`)는 접근성 출력만 안전하게 중지하며 게임은 계속 실행된 상태로 유지합니다.

---

## 핵심 단축키 요약

- **`/`** (도보 시 `Alt+/`): 모달 대시보드 열기/닫기 (`F` 연료, `S` 보호막, `H` 선체/열, `P` 전력 배분, `G` 시스템, `T` 표적, `N` 항법/FSD, `L` 위치/도킹, `C` 화물, `M` 미션, `W` 경고, `R` 통신, `A` 좌표, `I`/`K` 도움말).
- **`왼쪽 Alt` 비행 즉시 읽기:** `S` 속도·스로틀·`PROX`, `D` 목적지 거리·ETA, `H` 보호막·선체·열, `V` 한 줄 요약, `C` 3D 나침반·스쿠프 비콘, `G` 목적지 방향·각도, `R` 항로·FSD 준비, `M` 함선 메시지·손상 모듈, `O` 목표, `P` 행성 자세·고도, `A` 수평 유도음, `L` 도킹 패드 정렬, `T` 전투·생존 상태, `B` 3D 레이더 접촉.
- **전역 제어:** `Ctrl+Alt+F9` 도움말, `Ctrl+Alt+F10` 마지막 확인 상태 다시 듣기, `Ctrl+Alt+F11` 안내량 전환, `Ctrl+Alt+F12` 모드 중지(게임 유지).

전체 키 배치와 단계별 실전 비행 방법은 [플레이어 튜토리얼](tutorial-kr.md)을 참고하세요.

---

## 오프라인 테스트 및 검증

모든 단위 테스트는 게임 설치 없이 오프라인에서 한국어·영어 양쪽 로케일로 실행할 수 있습니다.

```powershell
uv run python -m compileall -q native src tests access.py access_gui.py

$env:ELITE_ACCESS_LANG='ko'
uv run python -m unittest discover -s tests -q
uv run python -m unittest native/test_scaleform_ui_handler.py native/test_radar_bridge.py native/test_stage2_scaleform_ui.py native/test_docking_bridge.py native/test_collision_bridge.py native/test_native_root_hub.py native/test_ship_state_hub.py native/test_frontier_tokens.py -q
```

`$env:ELITE_ACCESS_LANG='en'`으로도 동일하게 검증합니다. 자세한 기여 기준은 [개발자 가이드](developer-guide-kr.md)와 [AGENTS-kr.md](AGENTS-kr.md)를 참고하세요.

---

## 라이선스

- **소스 코드:** **GNU General Public License v3.0 이상 (`GPL-3.0-or-later`)**이 적용됩니다([LICENSE](LICENSE) 참고). 별도 CLA 없이 외부 기여를 환영하며, 소스 공개 의무(카피레프트)를 통해 폐쇄형 상업적 사유화를 방지합니다.
- **동봉 사운드스케이프 오디오 자산:** `src/elite_access/assets/soundscape/`의 `.wav` 파일은 GPL-3.0-or-later 소스 라이선스에서 제외되며 별도의 비상업적 출처 표기 조건이 적용됩니다([ATTRIBUTION.md](src/elite_access/assets/soundscape/ATTRIBUTION.md) 참고). 사용자가 원하는 `.wav` 파일로 자유롭게 교체할 수 있습니다.
- **서드파티 라이브러리:** `vendor/nvda-controller`는 **LGPL 2.1**이 적용됩니다([NOTICE.md](vendor/nvda-controller/NOTICE.md) 참고).
