# dist-artifact/index.html → Artifact 게시용 페이지 본문(doctype/head/body 없이)으로 변환
import re, sys
src, dst = sys.argv[1], sys.argv[2]
s = open(src, encoding='utf-8').read()
styles = re.findall(r'<style[^>]*>(.*?)</style>', s, re.S)
scripts = re.findall(r'<script type="module"[^>]*>(.*?)</script>', s, re.S)
assert len(scripts) == 1
font = ('<link rel="icon" href="data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%2064%2064%22%20width%3D%22256%22%20height%3D%22256%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22yf-g%22%20x1%3D%220%22%20y1%3D%220%22%20x2%3D%221%22%20y2%3D%221%22%3E%3Cstop%20offset%3D%220%22%20stop-color%3D%22%237cc0ff%22/%3E%3Cstop%20offset%3D%22.55%22%20stop-color%3D%22%233f8fe6%22/%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%232459c9%22/%3E%3C/linearGradient%3E%0A%3CradialGradient%20id%3D%22yf-h%22%20cx%3D%22.25%22%20cy%3D%22.1%22%20r%3D%22.8%22%3E%3Cstop%20offset%3D%220%22%20stop-color%3D%22%23fff%22%20stop-opacity%3D%22.45%22/%3E%3Cstop%20offset%3D%22.6%22%20stop-color%3D%22%23fff%22%20stop-opacity%3D%220%22/%3E%3C/radialGradient%3E%3C/defs%3E%3Cg%20transform%3D%22translate%280%200%29%20scale%281%29%22%3E%0A%3Crect%20width%3D%2264%22%20height%3D%2264%22%20rx%3D%2217%22%20fill%3D%22url%28%23yf-g%29%22/%3E%3Crect%20width%3D%2264%22%20height%3D%2264%22%20rx%3D%2217%22%20fill%3D%22url%28%23yf-h%29%22/%3E%0A%3Cg%20fill%3D%22none%22%20stroke%3D%22%23fff%22%20stroke-width%3D%226.4%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%0A%3Cpath%20d%3D%22M32%2050V36L21.5%2024.5%22/%3E%3Cpath%20d%3D%22M32%2036L42.2%2022.6%22/%3E%3C/g%3E%0A%3Ccircle%20cx%3D%2218.6%22%20cy%3D%2220.6%22%20r%3D%224.6%22%20fill%3D%22%23fff%22/%3E%0A%3Cpath%20d%3D%22M47.8%2015.3L46.4%2025.6L38.2%2019.3Z%22%20fill%3D%22%23fff%22%20stroke%3D%22%23fff%22%20stroke-width%3D%222.4%22%20stroke-linejoin%3D%22round%22/%3E%0A%3C/g%3E%3C/svg%3E">'
        '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;600;700;800&display=swap">')
extra = "body{font-family:'Pretendard Variable',Pretendard,'Noto Sans KR',-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo',sans-serif}"
open(dst, 'w', encoding='utf-8').write(
    f'<title>Y:Fin 청년 금융 설계</title>\n{font}\n<style>{"".join(styles)}{extra}</style>\n<div id="root"></div>\n<script type="module">{scripts[0]}</script>\n')
