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
- 배포 코드 묶음은 스택의 비공개 S3 버킷 `release/app.tar.gz`에 저장한다. 비밀 설정을 옮기는 동안 사용한 `runtime/backend.env` 객체와 버전은 삭제했다.

인프라 정의는 [finpath-single-server.yaml](finpath-single-server.yaml)에 있다. CloudFront VPC origin 자체는 현재 스택 외부에서 생성됐으며, 스택의 `VpcOriginId` 매개변수로 참조한다. 스택을 삭제할 때는 이 VPC origin도 별도로 정리해야 한다.

EC2는 외부 PostgreSQL, Neo4j, OpenAI에 연결하기 위해 공개 IP를 가진 서브넷에서 송신한다. 보안 그룹의 수신 규칙은 VPC origin 서비스 보안 그룹으로 제한된다. 브라우저와 CloudFront 사이에는 HTTPS를 사용하고, CloudFront와 EC2 사이의 HTTP 연결은 VPC 내부 경로를 사용한다.

EC2, EBS, 공개 IPv4, CloudFront, Secrets Manager 등의 사용량에 따라 비용이 발생한다. 지원 크레딧의 잔액과 적용 조건을 AWS Billing에서 확인해야 한다.
