# Anti-corruption 메모

알려진 endpoint 이동은 `krheritage.transport._aliases`에서 해결한다.

| Old URL | New URL |
| --- | --- |
| `https://apis.data.go.kr/1550246/recodeImageView` | `https://apis.data.go.kr/1550246/recordImageView` |

Legacy URL을 호출하면 `DeprecationWarning`을 발생시키고 replacement URL을 반환한다.

## 형식 변경 감지 (2026-12-02)

모델 필드는 거의 다 선택이라 원천 key가 없으면 조용히 None이 된다. 0.1.1에서 행사 alias가 실제
응답과 달라 운영에서 행사 5,306건의 기간·장소가 전부 None이었던 것이 같은 부류다. 그래서
endpoint마다 "원천이 보내는 필드 → key 별칭" 표를 서비스 옆에 둔다(`LIST_SCHEMA`·`DETAIL_SCHEMA`·
`IMAGE_SCHEMA`는 `krheritage.services.search`, `EVENT_SCHEMA`는 `krheritage.services.event`). 별칭은
모델의 pydantic alias에서 만든다(`krheritage._drift.model_aliases`) — 파서와 같은 표다.

- 응답의 **모든 행에서** 어떤 선언 필드의 별칭이 하나도 없으면 `SchemaDriftError`
  (`PayloadParseError` 하위)를 낸다. 예외에는 endpoint, 사라진 필드와 별칭(`missing_fields`),
  별칭에 안 맞는 key 최대 10개(`unmapped_keys`)만 싣고 값은 싣지 않는다.
- 빈 CDATA 같은 빈 값은 key가 있는 것으로 본다. 일부 행에만 key가 없는 것도 정상이다.
- 선언 표는 2026-12-02 live 응답으로 맞췄다(`tests/fixtures/live_keys_2026-12-02.json`, key 이름만).
  목록의 `imageUrl`(상세에만 온다), 행사의 `subTitle2`(오지 않는다), 파생 필드는 선언하지 않는다.
  GIS `spca`는 live가 오류 코드 500을 돌려주는 상태라 검사하지 않는다.
- 이미지 목록은 `imageUrl` 없는 행을 버리므로, 검사는 `<item>`의 원래 자식 tag를 본다 — tag 이름이
  바뀌면 0장이 아니라 실패다.
- khs.go.kr는 잘못된 요청에 HTTP 200 HTML 오류 page를 준다. 그것을 빈 결과로 읽지 않고
  `PayloadParseError("HTML page instead of an API response")`로 실패시킨다.
- 끄는 손잡이: `HeritageClient(schema_drift="warn")`은 `krheritage` logger 경고만 남긴다. 기본 `"raise"`.
- 표의 각 필드는 `SourceField(aliases, verified, source)`다(krforest·knps·khoa 등과 같은 API). 지금은 전부
  2026-12-02 실측이라 `verified=True`다. `verified=False` 필드만 사라지면 경고만 내고, 검증 필드와 함께
  사라지면 예외 메시지에 `[미검증]`, 속성 `unverified_fields`로 싣는다. 승격은 읽기 전용 GET으로 key
  이름을 `tests/fixtures/live_keys_<날짜>.json`에 남기고 표에서 `live(...)`로 바꾸는 것이다.
- 모든 drift(경고·예외)는 `krheritage` logger에 필드·key 이름만으로 남는다.
- HTML 판정은 root tag의 XML namespace를 떼고 본다(XHTML `{http://www.w3.org/1999/xhtml}html`).
