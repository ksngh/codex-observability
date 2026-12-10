# Codex Observability Dashboard

Codex Desktop, Codex CLI, Claude Code의 응답, 도구 실행, Context 변화와 토큰 사용량을 로컬에서 탐색합니다. 클라이언트가 기록한 데이터에 따라 표시 범위가 달라집니다.

## 시작하기

macOS Apple Silicon, Python 3.12 이상, Node.js 20.19 이상 또는 22.12 이상, npm, uv, Codex CLI가 필요합니다. 검증에는 Python 3.12.16, Node.js 25.9.0, Codex CLI 0.171.0을 사용했습니다.

~~~bash
git clone https://github.com/ksngh/codex-observability.git
cd codex-observability
make setup
make doctor
make dev
~~~

브라우저 주소는 [http://localhost:3000](http://localhost:3000)입니다. API는 로컬 포트 8765에서 실행됩니다. 경로 설정은 .env.example을 참고해 .env에 추가합니다.

### 현재 열려 있는 Codex Desktop 채팅

Codex 채팅에서 실행되는 셸에서 현재 로컬 세션 파일을 라이브 소스로 등록합니다.

~~~bash
./scripts/watch-codex-chat.sh
~~~

일반 터미널에서는 채팅 UUID를 인자로 전달하거나 **Import local trace**에서
해당 Codex 세션 JSONL을 선택한 뒤 **Watch this file for live updates**를
체크합니다. 명령이 출력하는 링크는 대시보드의 해당 세션을 엽니다.
도구 호출·결과, 완료 응답 ID와 토큰 사용량은 로컬 파일에 기록될 때 갱신됩니다.
현재 구동 중인 채팅의 Wire Request 및 Prepared Prompt는 이 경로에서 제공되지
않습니다. **Import local trace → Live watches**에서 감시를 끌 수 있습니다.

### 새 Desktop 실행에서 Rollout 활성화

~~~bash
./scripts/desktop-observe.sh --check
./scripts/desktop-observe.sh --launch
~~~

활성 작업을 마친 뒤 ChatGPT Desktop을 정상 종료한 상태에서 두 번째 명령을
실행합니다. Launcher는 한 번의 앱 시작에만 Trace 환경변수를 전달합니다.
기존 ChatGPT 로그인과 설정을 사용합니다. 다시 열린 앱에서 로컬 턴을 시작한
뒤 대시보드에 Rollout 번들이 나타나는지 확인합니다. 같은 엔진의 다른 로컬
채팅도 기록될 수 있습니다. 설치된 앱에 포함된 CLI 엔진의 Trace 생성과
정확히 같은 바이너리의 리플레이를 검증했습니다. GUI 재시작 이후의 환경변수
전달과 기존 데몬이 있는 경우의 동작은 별도 확인이 필요합니다.

### Codex CLI

다른 터미널에서 Launcher를 실행합니다. 분석할 작업 경로에서 Launcher의 절대 경로를 호출해도 됩니다.

~~~bash
./scripts/codex-observe.sh
./scripts/codex-observe.sh exec "Inspect this repository and run its tests."
~~~

Launcher가 CODEX_ROLLOUT_TRACE_ROOT를 설정하고 로컬 세션에는 --no-daemon을 사용합니다. 기록 디렉터리는 기본적으로 .local/traces/writer-<sha256>/입니다. 인자는 기존 Codex CLI로 전달됩니다.

### Claude Code

Claude Code를 설치하고 기존 Claude 계정 또는 설정한 공급자 인증으로 사용합니다.
자동 수집용 비대화형 호출은 다음과 같습니다.

~~~bash
./scripts/claude-observe.sh "Read this repository and summarize its tests"
~~~

Launcher는 Claude의 stream-json을 표준 출력으로 전달하면서 로컬에도 저장합니다.
대화형 Claude Code는 기존 명령으로 실행하고, 필요한
~/.claude/projects/.../<session>.jsonl 파일만 **Import local trace**에서 선택해
라이브 감시합니다. 별도의 전역 hook이나 설정 변경은 필요 없습니다.

Claude 관측 범위는 응답 ID, 노출된 응답 블록, 도구 사용·결과, 보고된 토큰
사용량입니다. SDK가 제공하는 retry와 자식 도구 관계도 표시합니다. 요청 참조가
포함된 Claude Code 2.1.337 세션 JSONL에서는 **Reconstructed Context**와
**Context Diff**를 볼 수 있습니다. Raw Request와 Prepared Prompt는
제공하지 않습니다. [Claude Code 설치](https://code.claude.com/docs/en/setup) · [Claude Code 스트림 가이드](https://code.claude.com/docs/en/headless)

## Trace 분석

1. **Sessions**에서 실행을 열고 Turn을 선택합니다.
2. **Graph**의 노드와 **Waterfall**의 시간 구간을 탐색합니다. 도구 실행과 결과가 다음 요청에 포함된 관계는 기록된 ID를 사용합니다.
3. 추론 노드에서 **Prepared Prompt**, **Raw Request**, **Raw Response**, **Context**와 **Context Diff**를 엽니다. Context는 Prepared, Wire, Reconstructed를 전환할 수 있습니다. 요청 상태 참조가 앞선 캡처를 가리키면 복원 누락이 표시됩니다.
4. **Context Analyzer**에서 항목별 바이트 크기와 실제 토큰 사용량을 확인합니다. **Tool Analytics**에는 도구 분류, 실패율, 반복 인자와 결과 포함 관계가 표시됩니다.
5. **Experiments**에서 실행을 선택하고 구성 차이와 테스트 결과를 입력합니다. 작업 성공은 입력된 외부 평가로 저장됩니다.

검증 실행에서 Codex는 작은 계산기 저장소를 읽고, 오류를 수정하고, unittest를 통과시켰습니다. 추론 7회, 도구 실행 16회와 토큰 사용량을 확인했습니다. 첫 두 Prepared Context에는 각각 12개와 15개 항목이 있었습니다. 별도 CLI 실행으로 Compaction과 Subagent 관계를 확인했습니다. [검증 기록](docs/discovery.md)

### 기존 기록 가져오기

**Import**에 번들 디렉터리나 JSONL 파일의 로컬 절대 경로를 입력합니다. 기본 허용 범위는 프로젝트의 .local, Codex의 sessions 및 archived_sessions, Claude Code의 projects입니다. 추가 경로는 OBS_IMPORT_ROOTS에 콜론으로 구분해 등록합니다. 자동 감시할 JSONL 경로는 OBS_WATCH_FALLBACK에 지정할 수 있습니다.

Rollout 기능을 사용할 수 없으면 기존 Session JSONL을 가져오거나 아래처럼 CLI 이벤트를 수집합니다.

~~~bash
mkdir -p .local
codex exec --json "Inspect this repository" > .local/run.jsonl
~~~

**Demo**는 합성 예제를 별도 뷰에 로드합니다. 실제 캡처 집계에 포함되지 않습니다.

## 관측 범위

| 관측 항목 | Codex CLI 0.171.0 Rollout Trace |
| --- | --- |
| 개별 추론, 모델, 상태, 지연, 사용량 | 기록된 호출별 값 |
| Prepared Prompt 및 WebSocket 요청 | 별도 Payload로 확인 |
| 모델 응답 | 출력 항목과 사용량을 담은 스트림 요약 |
| Context Diff | 수집한 항목을 기준으로 추가·제거·수정 비교 |
| Compaction, Subagent | 기록된 체크포인트, 요청, 자식 관계 표시 |
| 실시간 | CLI의 열린 번들에서 확인 |
| JSONL Fallback | 응답 ID, 도구, 사용량 일부. Wire Request 사용 불가 |

Codex 0.171.0의 v3 Trace를 검증했습니다. 다른 버전에서 수집 시
지원되는 스키마와 동일한 기록·리플레이 바이너리가 필요합니다.
현재 Desktop 채팅의 로컬 JSONL 감시와 Desktop에 포함된 엔진의 v3 Trace
생성을 검증했습니다. GUI 재시작 이후의 Raw Request 수집과 Codex의 실제
retry 계보는 추가 검증이 필요합니다. Codex Rollout 스트림 델타, 추론별 TTFT, 모델이 서버에서 관리하는
전체 Context와 비공개 추론 과정은 이 소스에서 관측할 수 없습니다.
OTEL 수집은 미구현 상태입니다. [Capability Matrix](docs/observability-capability-matrix.md)

## 문제 해결

- **빈 화면** · make doctor로 CLI와 reducer를 확인하고, Launcher 출력의 trace root가 Dashboard 설정과 일치하는지 확인합니다.
- **Writer 불일치** · OBS_CODEX에 기록 시 사용한 CLI를 지정하거나, 같은 실행 파일로 codex debug trace-reduce를 실행해 해당 번들의 state.json을 준비합니다.
- **요청을 열 수 없음** · Fallback 사용, 캡처 제한 또는 원본 번들 이동 여부를 Inspector에서 확인합니다.
- **지연된 이벤트** · Live 모드와 Collector 상태를 확인합니다. Historical 모드에서는 브라우저 자동 갱신이 일시 중지됩니다.
- **포트 충돌** · 포트 3000 및 8765에서 실행 중인 프로세스를 확인합니다.

## 검증 및 설계

~~~bash
make test
make build
make verify-trace BUNDLE=/absolute/path/to/trace-bundle
./scripts/capture_probe.sh
~~~

capture_probe.sh는 기존 ChatGPT 로그인으로 생성된 일회용 저장소를 분석해 실제 캡처를 검증합니다. 유닛 테스트와 Demo는 구독 호출 없이 실행됩니다.

- [아키텍처](docs/architecture.md) · [API 계약](docs/api-contract.md)
- [스키마](docs/codex-trace-schema.md) · [데이터 모델](docs/data-model.md)
- [Security and Privacy](docs/security.md) · [구현 현황](TASKS.md)
- [Desktop과 Claude Code 검증 기록](docs/desktop-and-claude.md)
