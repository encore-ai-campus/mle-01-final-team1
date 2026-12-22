// 공시 우대조건 원문을 항목별로 자른다(①②③, *, 1., - 표시 기준). 금리 판정은 하지 않고 나열만 한다.
export function splitConditions(text: string): string[] {
  const parts = text
    .replace(/\s+/g, ' ')
    .split(/(?=[①-⑳])|\s(?=\*\s?)|\s(?=\d{1,2}\.\s)|\s(?=-\s)|※/)
    .map((p) => p.replace(/^[①-⑳*\-\s]+/, '').trim())
    .filter((p) => p.length > 1)
  return parts.length ? parts : [text]
}
