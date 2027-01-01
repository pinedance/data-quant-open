# Quant Data Open - Data Branch (`output`)

이 브랜치는 `quant-data-open` 저장소의 자동화 스크립트가 수집한 **퀀트 분석용 데이터 파일**들을 전용으로 관리하고 제공하는 브랜치입니다.

## 📌 역할 및 의미

1. **관심사의 분리 (Separation of Concerns)**
   * 메인 소스 코드(`main` 브랜치)와 주기적으로 자동 갱신되는 수많은 데이터 파일들을 분리하여, 핵심 코드의 변경 이력(커밋 로그)의 가독성을 보존하고 저장소 커밋 오염을 방지합니다.
2. **GitHub Actions 자동 적재 데이터베이스**
   * GitHub Actions 워크플로우에 의해 매일/매월 주기적으로 크롤링 및 수집되는 ETF 가격 및 경제 지표 파일(JSON, TSV)들이 실시간으로 저장됩니다.
3. **GitHub Pages 빌드 원본**
   * 배포 파이프라인(`deploy.yml`)이 실행될 때, 이 브랜치에 적재된 최신 데이터 파일들을 내려받아 정적 웹 대시보드를 빌드하고 배포합니다.

## 📂 데이터 폴더 구조

도메인 우선 다축 계층(`<domain>/<region>/<subject>/<frequency>/<name>.<ext>`)으로 구성되어 있습니다.

* `listings/`: 국내 상장 증권·ETF·ETN (`kr/securities.json`) 및 해외 ETF (`us/etf.json`) 목록
* `equities/`: 국내·해외 ETF 일간 가격 데이터 (`kr/price/daily/{close,recent}.tsv`, `us/price/daily/close.tsv`)
* `macro/`: 글로벌 시장·국내 금리/거시/수출·미국 환율 지표 (`global/markets/daily/close.tsv`, `kr/rates/daily/yields.tsv`, `kr/indicators/monthly/core.tsv`, `kr/exports/monthly/daily-avg.tsv`, `us/fx/daily/rates.tsv`)
* `stats/`: 공통 시장 통계 (`market/trading-days.json`)

## ⚙️ 로컬 개발 환경 활용법

메인 소스 코드 브랜치(`main`)에서 로컬 빌드 및 분석 시 이 데이터 브랜치를 `./output` 폴더에 마운트하여 사용합니다.

```bash
# 최초 1회 연동 설정 (main 브랜치 루트 디렉토리에서 실행)
rm -rf output
git worktree add output output
```

로컬 빌드 전 최신 데이터로 업데이트하기:
```bash
cd output
git pull
cd ..
```
