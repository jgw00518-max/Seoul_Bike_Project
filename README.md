# 서울 따릉이 예측

`seoul_bike`는 사용자 Android 앱이고, `seoul_bike_admin`은 운영관리 Android 앱입니다. 두 앱이 `seoul_bike_client`의 HTTP 클라이언트를 공유합니다. 첨부 서버는 모델과 입력 자료를 포함해 `seoul_bike_api`로 통합했습니다.

## API 서버 실행

1. MySQL 8.0.19 이상에서 사용할 DB를 선택하고 `seoul_bike_api/schema.sql`을 적용합니다. 기존 DB에도 적용할 수 있으며 저장된 행은 보존합니다. 미수집 대여·반납 건수의 기본값이 NULL로 바뀝니다. 이전 버전에서 0으로 저장한 값은 그대로 유지됩니다.
2. `seoul_bike_api`에서 Python 가상환경을 만들고 `python -m pip install -r requirements.txt`를 실행합니다. 모델 저장 환경을 재현하려면 Python 3.14를 사용합니다. Linux에서 LightGBM을 로드하려면 시스템에 OpenMP 런타임(`libgomp`)이 필요합니다.
3. `.env.example`을 `.env`로 복사하고 실제 DB 접속 값과 서울 열린데이터광장 인증키를 입력합니다. `BIKE_DATA_MODE=live`에서 스케줄러가 최근 정시 재고, 대여·반납 이력, Open-Meteo 예보를 채웁니다. 빈 DB에서는 초기 수집이 진행되면서 예측이 가능해집니다.
4. 활성화한 가상환경에서 다음 명령으로 서버를 시작합니다.

```powershell
cd seoul_bike_api
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

`/docs`에서 API를 실행해 볼 수 있습니다. `/models/status`의 `loaded_stations_in_memory`에 1210, 1231, 1297, 4457, 4870, 4897이 표시되면 6개 모델이 로드된 상태입니다.

| 경로 | 반환 내용 |
| --- | --- |
| `GET /app/stations` | 대여소 좌표, 거치대 수, 실측 재고와 관측 시각 |
| `GET /app/stations/1297/predictions?hour=12` | 마지막 정시 실측 시각으로부터 12시간 후 예측 |
| `GET /app/stations/1297/predictions?hours=48` | 같은 기준 시각에서 계산한 최대 48개의 시간별 예측과 범위 |
| `GET /tasks/status` | 운영관리 앱에 표시하는 수집 스케줄러 상태 |

1297번의 앱 예측은 원점 실측 기상이 없을 때 번들의 중앙값 대치 경로를 사용합니다. 기존 엄격 API `/stations/1297/forecast`를 사용하려면 `station_1297_weather_observation`에 정시 실측 기상 자료가 필요합니다.

### 첨부 기록으로 실행

MySQL이나 외부 API에 연결하지 않고 확인하려면 `BIKE_DATA_MODE=snapshot`으로 바꾸고 같은 서버 명령을 사용합니다. 서버는 포함된 CSV의 재고 및 기상 데이터를 읽어 저장된 모델을 실행하며, 앱 상단에 **기록 재생**이 표시됩니다. 실측 재고의 마지막 시각은 2026-12-10 13:00 KST입니다. 새 데이터를 받으려면 `live`로 실행합니다.

## Flutter 앱 실행

Flutter와 Android SDK를 설치한 뒤 각 앱 디렉터리에서 실행합니다. Android Studio 에뮬레이터에서는 서버가 실행 중인 PC를 `10.0.2.2`로 접근합니다.

```powershell
cd seoul_bike
flutter pub get
flutter run --dart-define=BIKE_API_BASE_URL=http://10.0.2.2:8000
```

실제 기기에서 디버그 실행 시 `10.0.2.2` 대신 같은 네트워크에 있는 서버의 IP를 사용합니다. Android 릴리스 빌드에는 HTTPS API 주소를 지정합니다. 운영관리 앱은 `seoul_bike_admin`에서 같은 방식으로 실행합니다. 운영관리 앱의 점검 일정과 재배치 지시는 종전과 같이 앱 세션에서 관리합니다.

## 예측표와 즐겨찾기

- 예측 시간은 화면에 표시한 마지막 정시 관측 시각을 기준으로 하며, 각 행에 목표 시각(KST)을 표시합니다.
- 1231번의 회색 범위는 모델에 저장된 예측구간입니다. 다른 대여소는 최근 168시간의 동일 간격 실측 재고 변동 절댓값에서 90분위수를 구해 예측값 중심으로 참고 범위를 표시합니다. 두 실측값이 있는 쌍이 24개 미만이면 해당 시간에는 범위를 표시하지 않습니다.
- 지도에서 즐겨찾기 대여소는 금색 별로 표시됩니다. **즐겨찾기만 보기**는 지도와 지도 검색에 적용됩니다.
- 즐겨찾기 탭에서 별을 눌러 해제하면 대여소가 지도 필터에서 즉시 빠집니다. 탭의 붉은 항목 또는 되돌리기 아이콘을 5초 안에 누르면 다시 등록됩니다. 즐겨찾기 목록과 필터는 기기에 저장됩니다.
