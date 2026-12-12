# EliteDangerousAccess — 알려진 이슈 및 현재 제한 사항

> **언어 / Language:** [English (KNOWN-ISSUES.md)](KNOWN-ISSUES.md) | 한국어 (KNOWN-ISSUES-kr.md)  
> **관련 문서:** [README](../README-kr.md) | [로드맵](ROADMAP-kr.md) | [플레이어 튜토리얼](../tutorial-kr.md) | [코드 QA 기준](../CODE-QA-kr.md)  
> **최종 갱신:** 2026-12-12 (KST)

현재 `main` 기준에서 알려진 제한 사항, 의도된 안전 차단(fail-closed) 동작, 그리고 실사용 시 우회 방법을 정리합니다.

---

## 1. 게임플레이 및 기능 범위 제한

1. **Odyssey 도보(On-Foot) 모드는 아직 `main`에 미지원:**
   - 도보 공간 이동과 슈트 HUD 지원은 별도 브랜치에서 개발 중이며 아직 병합되지 않았습니다.
   - **우회 방법:** Odyssey를 보유한 계정은 **Live `Elite Dangerous: Horizons`**로 실행하세요(접근성 실행기가 실행 중이면 Frontier 런처를 자동으로 Live Horizons로 전환합니다). 실수로 Odyssey 도보 상태로 진입하면 모드가 즉시 경고하므로 게임을 닫고 런처 **VERSIONS**에서 **Elite Dangerous: Horizons**를 선택하세요.
2. **게임 내 트레이닝·파일럿 평가의 텔레메트리 한계:**
   - 게임 내 튜토리얼 구간에서는 `Journal.*.log`의 공식 라이브 이벤트(`LoadGame`, `Undocked`, `CollectCargo`, `ReceiveText` 등)가 기록되지 않으며, 체크포인트 링과 연습용 캐니스터도 교신(Contacts) 목록에 잡히지 않습니다.
   - **우회 방법:** [플레이어 튜토리얼](../tutorial-kr.md) 안내대로 트레이닝을 건너뛰고 **솔로 플레이(Solo Play)** 초보자 성계(`Matet`, `Sharur`, `Dromi`)에서 바로 익히시는 것이 훨씬 안정적입니다.
3. **정거장 외부 메일슬롯 수동 진입 미구현:**
   - 현재 수동 도킹 안내(`왼쪽 Alt + L`)는 정거장 내부의 **착륙 패드 정렬**을 지원하며, 정거장 바깥쪽 메일슬롯 정렬·진입 안내는 향후 로드맵 항목입니다.
   - **우회 방법:** 정거장 도킹 시 **고급 도킹 컴퓨터(Advanced Docking Computer)**와 **슈퍼크루즈 보조(Supercruise Assist)** 장착을 권장합니다.
4. **아직 구현되지 않은 게임 활동:**
   - **FSS/DSS 심화 탐사**, **SRV 지상 주행**, **소행성 채굴·정제**, **GalNet 뉴스 뷰어**, **Powerplay 2.0** 전체 화면은 [로드맵](ROADMAP-kr.md)에 예정되어 있으며 아직 미지원 상태입니다.
5. **전투 Phase 2A 라이브 은하 검증 범위:**
   - 순수 수동 오디오 전투 조준은 Combat Training 1웨이브(`Solar Fluke`) 실게임 격파와 오프라인 회귀 테스트로 검증되었으나, 라이브 은하의 다수 함선 교전·서브시스템 정밀 공략·희귀 유틸리티 경계 사례는 Phase 2B에서 계속 보강할 예정입니다.
6. **행성 일반 자연 지형 수동 착륙:**
   - 행성 **지상 정착지(Surface Port)** 접근·착륙(`궤도 크루즈` -> `글라이드` -> `도킹 컴퓨터`)은 실비행 검증을 마쳤으나, 정착지 없는 맨땅 지형 수동 착륙(`landingGuide`)은 추가 실비행 튜닝이 남아 있습니다.

---

## 2. 게임 패치 및 런타임 제약

1. **Frontier 게임 패치 직후 메모리 브리지 안전 차단(Fail-Closed):**
   - 모든 읽기 전용 메모리 브리지는 검증된 `EliteDangerous64.exe` SHA-256(`ed5a8f8c...`, `acfbf3b2...`)에만 동작합니다. 새 게임 패치가 배포되면 잘못된 메모리 읽기나 오탐 발화를 막기 위해 새 빌드가 검증될 때까지 Scaleform UI·3D 메모리 브리지가 자동으로 비활성화됩니다.
   - 패치 대응 업데이트가 나오기 전에도 공식 `Journal.*.log`, `Status.json`, `Cargo.json`, `NavRoute.json`, `ModulesInfo.json` 기반 안내는 계속 정상 동작합니다.
2. **키 지정 모달창 + `Alt+Tab` 주의:**
   - 게임 내 키 지정 대기창이 열린 상태에서 `Alt+Tab`으로 창을 전환하면 `Alt` 키가 임시 바인딩으로 잡힐 수 있습니다. 적용(Apply) 전에 항상 취소(`Escape`)하거나 바인딩을 확인하세요.
3. **실행기 워커 재시작 시 수정된 Python 코드 미반영 (개발자 참고):**
   - `access-gui` 창 안의 워커 재시작 버튼은 같은 Python 프로세스 안에서 재시작하므로 수정된 `.py` 파일이 다시 로드되지 않습니다. 게임은 그대로 두고 실행기 창만 `Alt+F4`로 닫았다가 `EliteDangerousAccess.bat`를 다시 실행하세요.
4. **드물게 남아 있는 미해석 Frontier 현지화 토큰:**
   - 게임 업데이트로 새로 추가된 미션·정거장 문구 중 현재 매핑된 OVL 테이블에 없는 토큰은 충돌 없이 안전하게 정리되어 폴백됩니다. `$Token_Name;` 형태의 원시 토큰이 들리거나 무음이 발생하면 그대로 들린 문구와 함께 이슈로 제보해 주세요.
5. **운영체제 및 스크린 리더 지원 범위:**
   - 현재 **Windows 10/11 x64**, **NVDA**(Prism 연동), **Elite Dangerous Live 4.x** 환경에서 빌드·검증됩니다. Legacy 3.8, Linux/Proton, 기타 스크린 리더(JAWS·Narrator)는 아직 공식 검증되지 않았습니다.

---

## 3. 새 이슈 제보 방법

무음, 잘못된 포커스 읽기, 깨진 토큰, 지연 급증, 오디오 비콘 오류를 발견하시면 [이슈 템플릿](../.github/ISSUE_TEMPLATE/issue.yml)에 맞춰 당시 화면·상황, 누른 키, 실제로 들린 NVDA 음성 또는 오디오 출력을 적어 제보해 주세요.
