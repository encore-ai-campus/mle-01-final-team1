// 상담 캐릭터 피니(FinY) — 정적 이미지 원본: public/finy.svg (발표 자료 등에 사용)
// 화면에서는 부위별 애니메이션을 위해 같은 그림을 인라인 SVG로 그림 (애니메이션은 styles.css .finy-*)
import type { CSSProperties } from 'react'

export type FinyMood =
  | 'still' //    움직임 없음
  | 'idle' //     눈 깜빡임 + 새싹 흔들림
  | 'float' //    idle + 둥실둥실 (+ 처음 등장할 때 통통 인사)
  | 'thinking' // 갸웃거림 + 동전 반짝 (답변 생성 중)

export function Finy({ size = 32, mood = 'still', hello = false, style }: { size?: number; mood?: FinyMood; hello?: boolean; style?: CSSProperties }) {
  return (
    <svg
      viewBox="0 0 120 120" width={size} height={size} role="img" aria-label="피니 FinY"
      className={`finy finy-${mood}${hello ? ' finy-hello' : ''}`} style={{ flexShrink: 0, overflow: 'visible', ...style }}
    >
      <defs>
        <linearGradient id="finyBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#8fbcff" /><stop offset="0.55" stopColor="#4f86f2" /><stop offset="1" stopColor="#3561d8" />
        </linearGradient>
        <linearGradient id="finyLeaf" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4be3a4" /><stop offset="1" stopColor="#10a874" />
        </linearGradient>
        <linearGradient id="finyCoin" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffe08a" /><stop offset="1" stopColor="#f5a524" />
        </linearGradient>
      </defs>

      <ellipse className="finy-shadow" cx="60" cy="112" rx="30" ry="4" fill="#1e3a8a" opacity="0.14" />

      <g className="finy-move">
        <g className="finy-tilt">
          <g className="finy-sprout">
            <path d="M60 32 C60 25 60 20 61 13" stroke="#14ad78" strokeWidth="3.2" strokeLinecap="round" fill="none" />
            <path d="M60.5 22 C50 22 43.5 16 42.5 7.5 C53 7.5 59.5 13 60.5 22 Z" fill="url(#finyLeaf)" />
            <path d="M61 16.5 C66.5 9 74.5 6 83 8 C80 16.5 71.5 20 61 16.5 Z" fill="url(#finyLeaf)" />
          </g>

          <ellipse cx="21" cy="78" rx="6.5" ry="9" transform="rotate(-25 21 78)" fill="#4a80ee" />

          <ellipse cx="60" cy="69" rx="41" ry="39" fill="url(#finyBody)" />
          <ellipse cx="60" cy="69" rx="34.5" ry="32.5" fill="none" stroke="#ffffff" strokeOpacity="0.28" strokeWidth="2.2" />
          <ellipse cx="42" cy="48" rx="12" ry="6.5" transform="rotate(-32 42 48)" fill="#ffffff" opacity="0.38" />

          <g className="finy-eyes">
            <ellipse cx="47" cy="68" rx="5" ry="6.5" fill="#16234a" />
            <ellipse cx="73" cy="68" rx="5" ry="6.5" fill="#16234a" />
            <circle cx="48.8" cy="65.3" r="1.9" fill="#ffffff" />
            <circle cx="74.8" cy="65.3" r="1.9" fill="#ffffff" />
          </g>
          <ellipse cx="37.5" cy="79" rx="6" ry="3.6" fill="#ffa6bf" opacity="0.92" />
          <ellipse cx="82.5" cy="79" rx="6" ry="3.6" fill="#ffa6bf" opacity="0.92" />
          <path d="M54 78.5 Q60 85 66 78.5" stroke="#16234a" strokeWidth="2.6" strokeLinecap="round" fill="none" />

          <ellipse cx="94" cy="80" rx="6.5" ry="9" transform="rotate(25 94 80)" fill="#4a80ee" />
          <g className="finy-coin">
            <circle cx="99" cy="88" r="11" fill="url(#finyCoin)" stroke="#e08f16" strokeWidth="1.6" />
            <circle cx="99" cy="88" r="7.6" fill="none" stroke="#fff3c4" strokeOpacity="0.8" strokeWidth="1.2" />
            <path d="M94.6 84 L96.6 92 L99 86.3 L101.4 92 L103.4 84 M93.8 87.6 H104.2" stroke="#b06a06" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" fill="none" />
          </g>
          <g className="finy-spark" fill="#ffd34d">
            <path d="M110 70 l1.6 3.4 3.4 1.6 -3.4 1.6 -1.6 3.4 -1.6 -3.4 -3.4 -1.6 3.4 -1.6 z" />
          </g>
        </g>
      </g>
    </svg>
  )
}
