# 기술 솔루션 설계

> 교육용 가상 데이터. 실제 제품, 가격, 성능 또는 계약을 나타내지 않는다.

실행 모드: `demo`. demo는 규칙 기반 오케스트레이션 시연이며 실제 AI를 호출하지 않는다.

단계 상태: `draft`

## 구성 후보

| 가상 구성요소 | 수량 |
| --- | ---: |
| DEMO-GNSS | 10 |
| DEMO-ANT | 10 |

구성 후보이며 2cm 등 특정 정확도를 보장하지 않는다. 보정정보 이용료와 추가 인증비는 견적 범위에서 제외했다.

## 기술 확인질문

- 보정정보 수신 방식과 이용료를 확인해야 합니다.
- 현장시험에서 목표 정확도와 가용성을 검증해야 합니다.
- 실제 공급 가능 납기와 인증 요건을 담당자가 확인해야 합니다.

## 근거 참조

- input.environment
- input.interface
- input.quantity
- input.target_accuracy_cm
- catalog.products.DEMO-GNSS
- catalog.products.DEMO-ANT
