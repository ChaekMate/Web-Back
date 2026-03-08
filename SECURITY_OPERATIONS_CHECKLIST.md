# 보안 운영 체크리스트

## 1. 배포 전 필수 확인
- `ENVIRONMENT=production`, `DEBUG=false`로 실행한다.
- `SECRET_KEY_CURRENT`는 충분히 긴 랜덤 값으로 설정한다.
- `SECRET_KEY_FALLBACKS`에는 교체 기간 동안만 이전 키를 유지하고, 교체 완료 후 제거한다.
- `COOKIE_SECURE=true`, `COOKIE_SAMESITE=lax` 이상으로 운영한다.
- `FRONTEND_URL`, `CORS_ORIGINS`, `TRUSTED_HOSTS`, `COOKIE_DOMAIN`을 실제 운영 도메인 기준으로 맞춘다.
- 리버스 프록시/로드밸런서에서 HTTPS 종료 후 애플리케이션까지 신뢰 가능한 헤더만 전달한다.

## 2. 인증/세션
- 액세스 토큰은 짧게, 리프레시 토큰은 회전 가능하도록 유지한다.
- 인증 쿠키는 `HttpOnly`, `Secure`, `SameSite` 속성이 빠지지 않았는지 확인한다.
- 로그아웃 시 서버가 쿠키를 즉시 삭제하는지 확인한다.
- 관리자 계정은 일반 계정과 분리해 관리하고, 슈퍼 어드민 이메일 목록을 정기 검토한다.

## 3. CSRF/CORS
- 상태 변경 요청은 모두 동일 출처 또는 허용된 `Origin`에서만 받아야 한다.
- 쿠키 인증 요청은 `X-CSRF-Token`과 CSRF 쿠키가 함께 있어야 한다.
- `CORS_ORIGINS`에 와일드카드를 사용하지 않는다.
- `OPTIONS` preflight 응답에 운영 프론트 origin만 허용되는지 확인한다.

## 4. 권한/격리
- 관리자 API는 `require_admin` 또는 동등한 권한 검사를 반드시 통과해야 한다.
- `X-Tenant-ID`를 사용하는 경로는 기본 테넌트와 혼용되지 않게 검토한다.
- 새로운 관리자 기능을 추가할 때는 조회 가능 대상과 수정 가능 대상을 분리해 점검한다.

## 5. 입력 검증/외부 통신
- 새 API는 Pydantic 스키마 또는 동등한 검증 계층 없이 직접 입력을 받지 않는다.
- SQLAlchemy 바인딩 외의 raw SQL은 파라미터 바인딩만 사용한다.
- 외부 URL fetch가 필요한 기능은 `validate_outbound_url()`을 반드시 경유시킨다.
- 내부망, loopback, link-local 주소로 나가는 요청이 차단되는지 유지한다.

## 6. 레이트리밋/브루트포스
- `RATE_LIMIT_REQUESTS`, `AUTH_RATE_LIMIT_REQUESTS`, `AUTH_BRUTE_FORCE_MAX_ATTEMPTS`를 트래픽 기준으로 조정한다.
- 인증 실패 로그가 증가하면 임계치 초과 여부를 우선 확인한다.
- 프록시 뒤 운영 시 실제 클라이언트 IP가 rate limit 기준에 반영되는지 별도 점검한다.

## 7. 감사 로그/모니터링
- `audit_logs` 테이블 적재 여부를 정기 점검한다.
- 관리자 기능, 인증 실패, 토큰 재발급, 보안 차단 이벤트를 우선 모니터링한다.
- `request_id`가 프론트, 백엔드, 운영 로그에서 추적 가능한지 확인한다.

## 8. 에러 처리
- 운영 환경에서 `/docs`, `/redoc`가 비활성화되는지 확인한다.
- 5xx 응답에 내부 스택트레이스, SQL, 시크릿 값이 노출되지 않아야 한다.
- 보안 예외와 입력 검증 오류가 공통 포맷으로 응답되는지 확인한다.

## 9. 의존성/패치
- 정기 점검 명령:

```bash
venv/bin/pip check
HOME=/tmp venv/bin/pip-audit --local --cache-dir /tmp/pip-audit-cache
venv/bin/pytest tests -q
```

- 프론트 점검 명령:

```bash
npm run build
npm audit --audit-level=high --omit=dev
```

- 취약 패키지 교체 시 제거된 의존성이 venv에 남지 않도록 `pip show`, `pip uninstall`까지 확인한다.

## 10. 릴리스 승인 기준
- 백엔드 테스트 전체 통과
- 프론트 빌드 성공
- `pip check` 통과
- `pip-audit` 결과 `No known vulnerabilities found`
- 운영 도메인 기준 CORS/Cookie/Trusted Host 설정 반영
