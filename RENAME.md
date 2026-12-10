# Seoul Bike 프로젝트 개발 상태 및 모델 연결 안내

- Flutter 화면 구현 완료
- 현재 대여 가능 대수와 48시간 예측값은 예시 데이터
- 실제 FastAPI 서버 및 대여소별 모델 연결 예정

## 연결 작업 위치

사용자 앱의 코드는 `seoul_bike/`에 있습니다.

- `seoul_bike/lib/repository/bike_repository.dart`: 실제 API 호출 구현
- `seoul_bike/lib/main.dart`: `DemoBikeRepository`를 실제 API 구현으로 교체

팀원별 모델은 FastAPI 서버에서 통합하고, Flutter 앱은 공통 API를 통해 예측 결과를 받아 표시합니다.

대여소 번호를 기준으로 해당 모델의 결과를 연결하며, 서버의 예측 기준 시각과 1~48시간 후 예상 잔여 대수를 공통 형식으로 맞춥니다.

## 협업 방식

- 모델 담당자: 담당 대여소의 모델, 전처리 및 예측 실행 코드 제공
- FastAPI 담당자: 대여소별 모델 통합과 공통 예측 API 제공
- 앱 연결 담당자: API 응답을 Flutter 데이터 모델로 변환하고 화면에 연결

현재 UI 작업은 `DESIGN` 브랜치에서 공유합니다. 각자 작업 브랜치를 만들어 수정한 뒤 PR로 합칩니다.
