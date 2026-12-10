# 고객 요구 분석

> 교육용 가상 데이터. 실제 제품, 가격, 성능 또는 계약을 나타내지 않는다.

실행 모드: `demo`. demo는 규칙 기반 오케스트레이션 시연이며 실제 AI를 호출하지 않는다.

단계 상태: `complete`

## 확인한 요구

| 항목 | 값 |
| --- | --- |
| customer | 가상 고객 A, 야외 배송로봇 개발사 |
| project | 개방된 야외 시험장에서 배송로봇 10대의 위치 추정 시제품 검토 |
| quantity | 10 |
| budget_krw | 10000000 |
| target_accuracy_cm | 2 |
| environment | open_sky |
| interface | UART |
| delivery_weeks | 6 |
| notes | 정확도는 고객 목표이며 보장 성능이 아니다. 현장시험과 보정정보 수신 조건을 먼저 확인한다. 고객과 모든 수치는 교육용 가정이다. |

## 추가 확인질문

- 없음

## 근거 참조

- input.customer
- input.project
- input.quantity
- input.budget_krw
- input.target_accuracy_cm
- input.environment
- input.interface
- input.delivery_weeks
