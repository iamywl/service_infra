# Architecture Diagrams

이커머스 플랫폼의 다양한 관점별 아키텍처 구조도.

## 목록

| # | 파일 | 관점 | 설명 |
|---|------|------|------|
| 01 | [01-overall-architecture.svg](01-overall-architecture.svg) | 전체 아키텍처 | 서비스, 데이터 레이어, 플랫폼, VM 토폴로지 통합 뷰 |
| 02 | [02-service-communication.svg](02-service-communication.svg) | 서비스 통신 | HTTP 동기 호출, AMQP 비동기 이벤트, Saga 오케스트레이션 흐름 |
| 03 | [03-data-layer.svg](03-data-layer.svg) | 데이터 레이어 | PostgreSQL 7개 DB 스키마, Redis, RabbitMQ 토폴로지, Elasticsearch |
| 04 | [04-cicd-pipeline.svg](04-cicd-pipeline.svg) | CI/CD 파이프라인 | GitHub Actions → Harbor → ArgoCD GitOps 배포 흐름 |
| 05 | [05-infrastructure-topology.svg](05-infrastructure-topology.svg) | 인프라 토폴로지 | 4개 클러스터 (dev/platform/staging/prod) VM 배치 및 네트워크 |
| 06 | [06-security-network-policy.svg](06-security-network-policy.svg) | 보안 정책 | NetworkPolicy, RBAC, Pod Security Standards, Secrets 관리 |

## 보는 방법

SVG 파일은 브라우저에서 직접 열거나, VS Code에서 미리보기로 확인할 수 있다.

```bash
# 브라우저에서 열기
open docs/diagrams/01-overall-architecture.svg

# 또는 VS Code 미리보기
code docs/diagrams/01-overall-architecture.svg
```
