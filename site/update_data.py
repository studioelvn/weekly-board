# 노션 '주간업무일지 DB' → data.js (웹 화면 자료)
# 노션에서 바로 읽기 : NOTION_TOKEN, NOTION_DB_ID 환경변수 설정 후  python update_data.py
# 파일로 시험       : python update_data.py --file sample_rows.json
# 표준 라이브러리만 씀(깃헙 액션스에서 설치 없이 실행)
import json, os, re, sys, datetime, urllib.request

KST = datetime.timezone(datetime.timedelta(hours=9))
API = 'https://api.notion.com/v1'

def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 method='POST' if body is not None else 'GET',
                                 headers={'Authorization': 'Bearer ' + os.environ['NOTION_TOKEN'],
                                          'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

CORE = ('주', '담당자', '프로젝트명', '이번 주 업무내용', '다음주 진행예정')

def val(p):
    # 노션 칸 값 → 글 · 목록 · 날짜. 나중에 노션에 칸을 더해도 여기서 그대로 읽힘
    if not p: return None
    k = p['type']
    if k in ('title', 'rich_text'): return ''.join(x['plain_text'] for x in p[k])
    if k in ('select', 'status'): return (p[k] or {}).get('name')
    if k == 'multi_select': return [o['name'] for o in p[k]]
    if k == 'people': return [x.get('name', '') for x in p['people']]
    if k == 'date':
        d = p['date'] or {}
        return {'start': d.get('start'), 'end': d.get('end')} if d.get('start') else None
    if k == 'checkbox': return p['checkbox']
    if k == 'number': return p['number']
    return None

def from_notion():
    db = os.environ['NOTION_DB_ID']
    meta = call('/databases/' + db)
    props = {n: p['type'] for n, p in meta['properties'].items()}
    who = meta['properties'].get('담당자', {})
    people = [o['name'] for o in who.get('select', {}).get('options', [])] if who.get('type') == 'select' else []
    rows, cur = [], None
    while True:
        body = {'page_size': 100}
        if cur: body['start_cursor'] = cur
        res = call('/databases/' + db + '/query', body)
        for pg in res['results']:
            r = {n: val(p) for n, p in pg['properties'].items()}
            if isinstance(r.get('주'), dict): r['주'] = r['주']['start']
            if isinstance(r.get('담당자'), list): r['담당자'] = ', '.join(r['담당자'])
            r['_created'] = pg.get('created_time')  # 주 칸이 비었을 때 쓰는 기준일
            rows.append(r)
        if not res.get('has_more'): break
        cur = res['next_cursor']
    return {'source': '노션 주간업무일지', 'people': people, 'props': props, 'rows': rows}

def monday(s):
    d = datetime.date.fromisoformat(s[:10]); return d - datetime.timedelta(days=d.weekday())

DATE = re.compile(r'\((\d{1,2})[./](\d{1,2})\)')
def lines(s, wk):
    out = []
    for ln in (s or '').splitlines():
        t = re.sub(r'^[\s•·\-*▷]+', '', ln).strip()
        if not t: continue
        m = DATE.search(t); d = None
        if m:
            mo, dy, y = int(m.group(1)), int(m.group(2)), wk.year
            if mo < wk.month - 6: y += 1
            elif mo > wk.month + 6: y -= 1
            try: d = datetime.date(y, mo, dy).isoformat()
            except ValueError: d = None
        out.append({'t': t, 'd': d})
    return out

def guess_week(r):
    # 주 칸이 비면 : 업무내용 속 첫 날짜 (12.8) → 그 주 월요일, 날짜도 없으면 노션에 줄을 만든 날의 주
    c = r.get('_created')
    base = (datetime.datetime.fromisoformat(c.replace('Z', '+00:00')).astimezone(KST).date()
            if c else datetime.datetime.now(KST).date())
    for key in ('이번 주 업무내용', '다음주 진행예정'):
        for x in lines(r.get(key), monday(base.isoformat())):
            if x['d']:
                wk = monday(x['d'])
                return wk - datetime.timedelta(days=7) if key == '다음주 진행예정' else wk
    return monday(base.isoformat())

def build(src):
    rows = []
    for r in src['rows']:
        if not r.get('담당자'): continue  # 담당자가 빈 줄은 올리지 않음
        wk = monday(r['주']) if r.get('주') else guess_week(r)
        ext = {k: v for k, v in r.items() if k not in CORE and not k.startswith('_') and v not in (None, '', [], False)}
        rows.append({'week': wk.isoformat(), 'who': r['담당자'], 'project': (r.get('프로젝트명') or '').strip() or '(프로젝트 미기재)',
                     'now': lines(r.get('이번 주 업무내용'), wk), 'next': lines(r.get('다음주 진행예정'), wk), 'ext': ext})
    people = src.get('people') or []
    for r in rows:
        if r['who'] not in people: people.append(r['who'])
    rows.sort(key=lambda r: (r['week'], r['who'], r['project']))
    props = {k: v for k, v in (src.get('props') or {}).items() if k not in CORE}
    now = datetime.datetime.now(KST).strftime('%Y-%m-%d %H:%M')
    return {'meta': {'source': src.get('source', '노션'), 'updated': now, 'props': props}, 'people': people, 'rows': rows}

if __name__ == '__main__':
    src = json.load(open(sys.argv[2], encoding='utf-8')) if len(sys.argv) > 2 and sys.argv[1] == '--file' else from_notion()
    data = build(src)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data.js')
    open(out, 'w', encoding='utf-8').write('window.DATA=' + json.dumps(data, ensure_ascii=False) + ';\n')
    print(len(data['rows']), 'rows ·', len(data['people']), 'people ·', data['meta']['updated'])
