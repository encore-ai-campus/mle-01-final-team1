# 서울 리전 배포

현재 프런트엔드 주소: https://yfin-cashcatch.vercel.app

AWS 백엔드 확인 주소: https://d24tleo5oupk43.cloudfront.net/api/health

- 리전: `ap-northeast-2`
- CloudFormation 스택: `finpath-seoul`
- 서버: Amazon Linux 2023 EC2, `t3.medium`, 30 GiB 암호화 EBS
- 진입 경로: Vercel 프런트엔드 → `/api/` 외부 프록시 → CloudFront HTTPS → VPC origin → EC2 Nginx → FastAPI Docker 컨테이너
- 프런트엔드는 Vercel Hobby 프로젝트에서 제공한다. [Vercel 라우팅 설정](../../frontend/vercel.json)이 `/api/` 요청을 AWS로 전달한다.
- EC2의 `/srv/finpath/frontend`에는 최초 배포본도 남아 있지만, 현재 안내하는 프런트엔드 주소는 Vercel이다.
- 서버 보안 그룹은 CloudFront VPC origin 서비스 보안 그룹에서 오는 80번 포트만 허용한다. SSH 포트는 열지 않았고 Systems Manager로 관리한다.
- 환경 설정은 Secrets Manager의 `finpath-seoul/backend-env`에 저장한다. 로컬 `.env`는 배포 묶음과 Docker 빌드 컨텍스트에서 제외한다.
- 백엔드 Docker 이미지와 배포 스크립트는 스택의 비공개 S3 버킷 `release/<커밋 SHA>/`에 저장한다. 비밀 설정을 옮기는 동안 사용한 `runtime/backend.env` 객체와 버전은 삭제했다.

## 자동 배포

`main`에 병합된 뒤 [CI](../../.github/workflows/ci.yml)가 성공하면 변경된 영역을 자동 배포한다.

- `backend/` 변경: PR에서는 Docker 이미지 빌드가 성공하는지 확인한다. `main`에서는 CI 통과 후 GitHub Actions가 Docker 이미지를 빌드하고 비공개 S3에 저장한다. Systems Manager가 서울 리전 EC2에서 동일한 이미지를 받아 실행한다. 이미지 파일과 배포 스크립트의 SHA-256을 서버에서 확인한다.
- `frontend/` 변경: GitHub Actions가 기존 Vercel 프로젝트에 프로덕션 배포한다. `https://yfin-cashcatch.vercel.app` 주소는 유지된다.
- PR과 수동 CI 실행은 배포하지 않는다. CI가 실패해도 배포하지 않는다.

AWS 권한은 `finpath-github-deploy` 역할을 GitHub OIDC로 임시 부여한다. 신뢰 정책은 `encore-ai-campus/mle-01-final-team1` 저장소의 `main` 브랜치로 제한하고, 역할 권한은 배포용 S3 객체 업로드와 해당 EC2의 SSM 명령 실행 및 결과 조회로 제한했다. AWS 액세스 키를 GitHub에 저장하지 않는다.

Vercel 연결을 위해 저장소의 **Settings → Secrets and variables → Actions → Repository secrets**에 아래 세 값을 등록해야 한다. 값을 채팅이나 Git에 올리지 않는다.

| 이름 | 가져오는 곳 |
| --- | --- |
| `VERCEL_TOKEN` | Vercel 계정의 **Settings → Tokens**에서 프로젝트 범위의 토큰 생성 |
| `VERCEL_ORG_ID` | Vercel 팀/계정 **Settings → General**의 ID 또는 `vercel link` 후 `.vercel/project.json`의 `orgId` |
| `VERCEL_PROJECT_ID` | `turbo-khaki-ar4hn1m` 프로젝트 **Settings → General**의 Project ID 또는 `.vercel/project.json`의 `projectId` |

토큰은 프로젝트 배포에 필요한 범위로 만들고, 만료 기간을 설정했다면 만료 전에 갱신한다. 세 값이 등록되지 않으면 프런트엔드 배포 단계가 실패한다.

인프라 정의는 [finpath-single-server.yaml](finpath-single-server.yaml)에 있다. CloudFront VPC origin 자체는 현재 스택 외부에서 생성됐으며, 스택의 `VpcOriginId` 매개변수로 참조한다. 스택을 삭제할 때는 이 VPC origin도 별도로 정리해야 한다.

EC2는 외부 PostgreSQL, Neo4j, OpenAI에 연결하기 위해 공개 IP를 가진 서브넷에서 송신한다. 보안 그룹의 수신 규칙은 VPC origin 서비스 보안 그룹으로 제한된다. 브라우저와 CloudFront 사이에는 HTTPS를 사용하고, CloudFront와 EC2 사이의 HTTP 연결은 VPC 내부 경로를 사용한다.

EC2, EBS, 공개 IPv4, CloudFront, Secrets Manager 등의 사용량에 따라 비용이 발생한다. 지원 크레딧의 잔액과 적용 조건을 AWS Billing에서 확인해야 한다.
