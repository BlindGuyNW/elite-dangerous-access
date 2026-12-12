# 변경 이력 (Changelog)

> **언어 / Language:** [English (CHANGELOG.md)](CHANGELOG.md) | 한국어 (CHANGELOG-kr.md)

**EliteDangerousAccess**의 주요 변경 사항과 마일스톤을 기록합니다.

---

## [1.0.0-beta.1] - 2026-12-12

### 주요 변경 사항

- **Live 4.x 핵심 함선 플레이 루프 완주 마일스톤:** 초보자 성계 졸업, 다구간 무역, 함선 업그레이드, 미션 수행, 순수 수동 오디오 전투까지 핵심 함선 게임 루프를 실비행으로 검증.
- **Odyssey 4.5 (`Law & Disorder`) 패치 대응 (`acfbf3b2...`):** 기존 Odyssey 4.4.2.1(`ed5a8f8c...`)과 함께 최신 Live 4.x 빌드의 검증된 vtable·풀·현지화·센서·Scaleform 테이블 지원 추가.
- **게임 원본 문구 정렬 및 다중 OVL 재귀 토큰 해석:** 다중 OVL 문자열 테이블에서 Frontier 현지화 토큰을 안전 차단 방식으로 재귀 해석하고, `Status.json` `GUI_FOCUS` 패널명과 Scaleform 라벨을 게임 원본 문구와 일치시켰으며, 실시간 Scaleform 포커스 위에 DataStore 미션 템플릿이 덮어씌워지는 문제를 차단.
- **통합 1-hop RAM 텔레메트리 (`ShipStateHub` 및 `DataFlowHub`):** 시계 동기화·안전 차단 가드를 갖춘 상시 읽기 전용 1-hop RAM 리더와 `LoadGame` 세션 상태 초기화 추가.
- **향상된 3D 공간 오디오 및 전투 Phase 2A:** 공유 Synthizer HRTF 장애물·위험 천체 사운드스케이프 비콘, 순수 수동 오디오 전투 조준(2음 음정 1 kHz 조준선, 사격 원뿔 연속 락온 톤, 교체 가능 WAV 뱅크, 3D 적대 사운드스케이프, 항법/전투 아비터), `SensorSystem` 실거리(m) 접촉 추적, 매끄러운 전투 비콘 전환, `DefenceSystem` 폴백, 순수 비행축 OS 키 반복 억제, 동적 활성 키바인딩 안내 통합.
- **순수 런타임 공개 저장소 및 오픈소스 라이선스 적용:** 검증된 빌드별 vtable 테이블을 `native/singleton_recipes.py`로 분리(`native/sensor_recipes.py`와 동일 구조)하고 오프라인 역공학 스캐너를 공개 런타임 트리에서 제외했으며, 소스 코드에 `GNU GPL-3.0-or-later`(`LICENSE`), 동봉 `src/elite_access/assets/soundscape/*.wav`에 별도 비상업적 출처 표기(`ATTRIBUTION.md`), `vendor/nvda-controller`에 LGPL 2.1(`NOTICE.md`) 범위를 명시.

---

## [0.1.0-beta.1] - 2026-12-06

### 주요 변경 사항

- **Windows x64 완전 포터블 릴리스:** Python, `uv`, Visual Studio Build Tools 설치 없이 압축 해제 후 `EliteDangerousAccess.bat`만으로 실행할 수 있도록 독립 CPython 3.11 런타임, 잠긴 의존성(`wxPython`, `synthizer`, `prism.dll` 포함 `prismatoid`), 정적 CRT(`/MT`) C++ 헬퍼를 패키징.
- **재현 가능한 멀티 머신 빌드:** `scripts/build_portable.ps1` 및 `.github/workflows/release.yml`로 로컬 Windows와 GitHub Actions(`windows-latest`)에서 동일한 포터블 ZIP을 빌드·스모크 검증.
- **공식 데이터 복원력 및 수집기 자동 탐지:** UTC 시계 오차 보정(`OfficialClockSync`), 0바이트 `Status.json` 점진 재시도, 일시 무효화 구간 위험 경보 중복 제거, FSD 탈출 정렬 공백 유지, 슈퍼크루즈 대시보드 연속성, 콕핏 빈 섹션 지연 처리, `native/build/elite-native-collector.exe` 자동 탐색 추가(`@jsy9180` 기여).
- **장비 장착(Outfitting) UI 명확화:** `ShopBrowserScreen` 슬롯 크기 호환성 및 `INCOMPATIBLE SLOT` 경고 복구, 보관 모듈 위치·이송 시간·가격 안내, 빠른 스크롤 중 구형 형제 패널 거부, `ShopGroupButton`·`ShopCategoryItem` 배지 개수 한/영 표시, `verbosity` 기반 스탯 요약 분기 적용.
- **메뉴·행성 비행·도킹·전투 QA 개선:** 옵션·키 설정 중첩 행, 성계 지도 HTML·토큰 누출, 열린 `HUDPopup` 포커스 우선순위, 메인 메뉴 하위 화면 닫힘 과도 상태, `OrbitalHudApp` 슈퍼크루즈·글라이드 읽기, 전투·도킹 단축키, 실행기 하트비트·중지 영수증 연속성 수정.
