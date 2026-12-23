// 번들 데이터(real.gen.ts) 조회 도우미. 로그인 전 랜딩 화면 예시용이고, 정보 화면은 /api/catalog를 쓴다.
import { infoItems, type InfoCategory, type InfoItem } from './mock'

export const byCategory = (c: InfoCategory) => infoItems.filter((i) => i.category === c)
export const findItem = (pred: (i: InfoItem) => boolean) => infoItems.find(pred)
