# API reference

## 공개 constant

- `krheritage.PROVIDER_NAME`: `python-krheritage-api`
- `krheritage.__version__`: package version

## 설정

`HeritageConfig.from_env()`는 명시 인자, 환경 변수, 기본값 순서로 설정을 결정한다.

## 공개 service

`HeritageClient`는 downstream ETL이 직접 호출할 수 있는 안정 service attribute를 제공한다.

- `client.search.list(...)`: `SearchKindOpenapiList.do`
- `client.search.details(ccba_kdcd, ccba_asno, ccba_ctcd)`: `SearchKindOpenapiDt.do`
- `client.search.iter_all_details(...)`: paginated list scan 후 detail fetch
- `client.search.images(ccba_kdcd, ccba_asno, ccba_ctcd)`: `SearchImageOpenapi.do` — `tuple[HeritageImage, ...]`(응답 순서). `client.heritage.images(...)`는 같은 호출의 alias
- `client.heritage.iter_all_details(...)`: 같은 public service 위의 detail-focused alias
- `client.event.by_month(year=..., month=...)`: `selectEventListOpenapi.do`
- `client.event.iter_months(...)`: 고정 월 또는 rolling range event scan
- `client.gis.spca(...)`: `GeoFeatureCollection` 형태의 GIS coordinate payload

Service는 `krheritage.models` instance를 반환한다. TripMate feature를 직접 만들지 않고 `python-krtour-map`을 감싸지도 않는다.

## Code

- `CityCode`
- `HeritageType`
- `HeritageDomain`
- `KoglLicense`
- `Lang`

## Model

- `HeritageKey`
- `HeritageSummary`
- `HeritageDetail` — `images`는 기본 빈 tuple이다. `details()`는 채우지 않으며, 이미지를 함께 쓰는 호출자가 `images()` 결과를 붙인다
- `HeritageImage` — `SearchImageOpenapi.do` 이미지 1장(`sn`·`image_url`=`imageUrl`·`image_nuri`=`imageNuri`·`description`=`ccimDesc`). live 응답은 이미지 전부를 `<item>` 하나 안에 `sn`/`imageNuri`/`imageUrl`/`ccimDesc` 반복으로 담으므로 문서 순서로 행을 복원한다. `imageNuri`는 원값 그대로다(2026-11-29 실측 `A/F`·`B/F`·`C/F`·`D/F`) — 공공누리 유형 코드표가 확인되지 않아 라이선스로 바꾸지 않는다
- `HeritageEvent` — live `selectEventListOpenapi.do` `<item>` 1회차. `sn`(=`seqNo`)은 회차마다 반복되므로 row 키는 `occurrence_key`; 좌표 없음, `address`는 `sido`+`gugun` 파생
- `GeoFeature`
- `GeoFeatureCollection`
- `PaginatedResult`
