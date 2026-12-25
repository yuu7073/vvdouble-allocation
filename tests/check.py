#!/usr/bin/env python3
"""採購開發中心 自動檢查。全程用示範資料與假資料庫，不會連到正式資料庫。

用法：python3 tests/check.py [index.html 的路徑]
需要：pip install playwright，以及可用的 Chromium
選用：npm i html2canvas@1.4.1，再設 VV_NODE_MODULES=node_modules 的路徑，才會測匯出圖片
結果：全部通過回傳 0，有任何一項不通過回傳 1
"""
import functools, http.server, os, re, sys, threading, traceback
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, '..', 'index.html')
PAGE = os.path.abspath(PAGE)
NM = os.environ.get('VV_NODE_MODULES', '')
SRC = open(PAGE, encoding='utf-8').read()
TABS = ['work', 'dev', 'sheets', 'form', 'overview', 'list', 'board', 'periods', 'sched', 'settings']
CHECKS = []


def check(group, name):
    def deco(fn):
        CHECKS.append((group, name, fn))
        return fn
    return deco


class Skip(Exception):
    pass


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


# ---------- 開頁 ----------
FAKE_FB = r"""
window.__writes=[];window.__reads=[];
window.firebase=(function(){
  var S=window.__fb||{user:null,data:{}};
  function get(p){return p.split('/').filter(Boolean).reduce(function(c,k){return c==null?null:(c[k]==null?null:c[k]);},S.data);}
  function snap(p){return {val:function(){return get(p);}};}
  function ref(p){
    function w(op){return function(v){window.__writes.push([op,p]);var r=Promise.resolve();r.key='x';return r;};}
    return {on:function(e,cb){window.__reads.push(p);cb(snap(p));},once:function(){window.__reads.push(p);return Promise.resolve(snap(p));},
      set:w('set'),update:w('update'),push:w('push'),remove:w('remove'),off:function(){}};
  }
  var cbs=[];var a={onAuthStateChanged:function(cb){cbs.push(cb);setTimeout(function(){cb(S.user);},0);},signOut:function(){cbs.forEach(function(f){f(null);});return Promise.resolve();},
    signInWithEmailAndPassword:function(){return Promise.reject(new Error('x'));}};
  function auth(){return a;}
  function database(){return {ref:ref};}
  return {initializeApp:function(){return {auth:auth,database:database,delete:function(){}};},auth:auth,database:database};
})();
"""


class Env:
    def __init__(self, browser, base):
        self.b, self.base = browser, base

    def open(self, query='?demo', size=(1440, 900), theme=None, fb=None):
        ctx = self.b.new_context(viewport={'width': size[0], 'height': size[1]}, accept_downloads=True)
        pg = ctx.new_page()
        pg.set_default_timeout(6000)
        pg.errs, pg.outside = [], []
        pg.on('pageerror', lambda e: pg.errs.append(str(e)))
        pg.on('dialog', lambda d: d.accept())

        def route(r):
            u = r.request.url
            if u.startswith(self.base):
                return r.continue_()
            f = os.path.join(NM, 'html2canvas/dist/html2canvas.min.js') if NM else ''
            if 'html2canvas' in u and f and os.path.exists(f):
                return r.fulfill(path=f, content_type='application/javascript')
            if re.search(r'firebasedatabase|identitytoolkit|sheets\.googleapis', u):
                pg.outside.append(u)
            return r.abort()
        ctx.route(lambda u: u.startswith('http'), route)
        if theme:
            ctx.add_init_script("try{localStorage.setItem('vvTheme','%s')}catch(e){}" % theme)
        if fb is not None:
            ctx.add_init_script('window.__fb=%s;%s' % (fb, FAKE_FB))
        pg.goto(self.base + '/' + os.path.basename(PAGE) + query)
        pg.wait_for_timeout(250)
        return pg


def tab(pg, t):
    pg.evaluate("t=>switchTab(t)", t)
    pg.wait_for_timeout(80)


def no_errors(pg):
    assert not pg.errs, '頁面出錯：' + '；'.join(pg.errs[:3])


# ---------- 資安 ----------
@check('資安', '原始碼沒有密碼、金鑰或 token')
def _(env):
    pats = {'API 金鑰': r'sk-(ant|proj)-[\w-]{10,}', 'GitHub token': r'gh[pousr]_\w{20,}|github_pat_\w+', 'Meta token': r'EAA[A-Za-z0-9]{40,}',
            '私密金鑰': r'BEGIN [A-Z ]*PRIVATE KEY', 'OAuth 密鑰': r'GOCSPX-[\w-]+',
            '寫死的密碼': r'''(?i)\b(password|passwd|pwd|pin|secret)\b['"]?\s*[:=]\s*['"][^'"\s]{4,}['"]'''}
    hit = [n for n, p in pats.items() if re.search(p, SRC)]
    assert not hit, '疑似出現：' + '、'.join(hit)


@check('資安', '原始碼沒有內嵌廠商、貨運、品檢名單')
def _(env):
    for k in ('vendors', 'freights', 'qcTypes'):
        m = re.search(r'DEFAULT_CONFIG\s*=\s*\{.*?\b%s:\[(.*?)\]' % k, SRC, re.S)
        assert m and not m.group(1).strip(), k + ' 的預設值不是空的'
    mails = set(re.findall(r'[\w.+-]+@[\w-]+\.[\w.]+', SRC)) - {'name@example.com'}
    assert not mails, '原始碼裡有 %d 個信箱' % len(mails)


@check('資安', '第三方程式有固定版本號')
def _(env):
    loose = [u for u in re.findall(r'<script[^>]+src="(https?://[^"]+)"', SRC)
             if not re.search(r'\d+\.\d+\.\d+', u) and 'accounts.google.com/gsi' not in u]
    assert not loose, '沒有版本號：' + '、'.join(loose)


@check('資安', '沒登入時只看得到登入畫面，也不讀任何資料')
def _(env):
    pg = env.open('', fb='{user:null,data:{}}')
    assert pg.evaluate("!document.getElementById('login').hidden"), '登入畫面沒有出現'
    assert pg.evaluate("window.__reads.length") == 0, '沒登入就去讀資料'
    assert not pg.evaluate("document.getElementById('page-work').innerText.trim()"), '沒登入就畫出工作台'
    no_errors(pg)


@check('資安', '不在名單的帳號進不去')
def _(env):
    pg = env.open('', fb="{user:{uid:'z',email:'z@example.com'},data:{allocation:{roles:{}}}}")
    assert pg.evaluate("!document.getElementById('login').hidden"), '登入畫面被解鎖'
    r = pg.evaluate("window.__reads.filter(function(p){return p.indexOf('/roles')<0;})")
    assert not r, '沒權限還是讀了 ' + '、'.join(r[:3])


@check('資安', '資料庫是空的時候不會自動寫回去')
def _(env):
    pg = env.open('', fb="{user:{uid:'u1',email:'a@example.com'},data:{allocation:{roles:{u1:{role:'admin',name:'A'}}}}}")
    assert pg.evaluate("document.getElementById('login').hidden"), '名單內的帳號進不去'
    for t in TABS:
        tab(pg, t)
    w = pg.evaluate("window.__writes")
    assert not w, '自動寫入：' + str(w[:3])


@check('資安', '輸入惡意文字不會被當成程式執行')
def _(env):
    pg = env.open()
    pg.evaluate("""()=>{window.__x=0;var b='<img src=x onerror="window.__x=1">';
      dbUpdate(ROOT+'/track/styles/d2',{name:b,vendor:b,owner:b,styleNo:b});
      dbUpdate(ROOT+'/items/tki1',{styleNo:b,vendor:b,notes:b,category:b});
      dbUpdate(ROOT+'/periods/tk1',{name:b,theme:b,elements:b,colorRatio:b});
      dbUpdate(ROOT+'/track/todos/q1',{text:b});dbUpdate(ROOT+'/track/sheetMeta/d2',{no:b});
      dbSet(ROOT+'/config/notes/work/n1',{t:b,c:'#FFF0B8',x:10,y:90,by:b,at:1});}""")
    for t in TABS:
        tab(pg, t)
        pg.wait_for_timeout(120)
        assert not pg.evaluate("window.__x"), t + ' 頁把文字當程式執行了'
    pg.evaluate("editItem('tki1')")
    tab(pg, 'dev')
    pg.evaluate("tkOpen='d2';renderDev();shOpen('d2')")
    pg.wait_for_timeout(200)
    assert not pg.evaluate("window.__x"), '編輯畫面把文字當程式執行了'


@check('資安', '示範模式不會連到正式資料庫')
def _(env):
    pg = env.open()
    for t in TABS:
        tab(pg, t)
    assert not pg.outside, '連到 ' + pg.outside[0][:80]


@check('資安', '一般帳號看不到採購排程與總覽金額')
def _(env):
    pg = env.open('?demo&role=staff')
    assert pg.evaluate("document.getElementById('tabSched').hidden"), '一般帳號看得到採購排程'
    pg.evaluate("ovMonth='2026-08'")
    tab(pg, 'overview')
    txt = pg.inner_text('#page-overview')
    assert 'NT$' not in txt and '總成本' not in txt, '一般帳號在總覽看得到金額'


# ---------- 每一頁 ----------
def sweep(env, theme, size):
    pg = env.open(size=size, theme=theme)
    bad = []
    for t in TABS:
        tab(pg, t)
        if not pg.evaluate("t=>document.getElementById('page-'+t).innerText.trim().length>0", t):
            bad.append(t + ' 是空白')
        over = pg.evaluate("document.documentElement.scrollWidth-document.documentElement.clientWidth")
        if over > 2:
            bad.append('%s 橫向超出 %dpx' % (t, over))
    no_errors(pg)
    assert not bad, '、'.join(bad)


for _t, _n in (('ice', '冰藍'), ('lilac', '紫霧'), ('dark', '暗色')):
    check('畫面', '電腦版 10 個分頁都正常（%s）' % _n)(functools.partial(sweep, theme=_t, size=(1440, 900)))
check('畫面', '手機版 10 個分頁都正常')(functools.partial(sweep, theme='ice', size=(390, 844)))


@check('畫面', '介面沒有 emoji')
def _(env):
    e = sorted(set(re.findall('[\U0001F300-\U0001FAFF\u2600-\u26FF\u2705\u274C\u2728\u2B50]', SRC)))
    assert not e, '出現 ' + ' '.join(e)


# ---------- 打字 ----------
def typing(env, t, sel, prep=None):
    """一個字一個字打，中途模擬同事更新資料，看字和游標還在不在"""
    pg = env.open()
    tab(pg, t)
    if prep:
        pg.evaluate(prep)
        pg.wait_for_timeout(80)
    pg.click(sel)
    pg.fill(sel, '')
    pg.click(sel)
    word = 'TW20 ab'
    for i, ch in enumerate(word):
        pg.keyboard.type(ch)
        if i in (2, 4):
            pg.evaluate("mockFire()")
        pg.wait_for_timeout(60)
    got = pg.evaluate("s=>{var e=document.querySelector(s);return e?[e.value==null?e.innerText:e.value,document.activeElement===e]:['(欄位不見)',false];}", sel)
    assert got[0] == word, '打「%s」變成「%s」' % (word, got[0])
    assert got[1], '打到一半游標跳掉'
    pg.wait_for_timeout(500)
    assert pg.evaluate("s=>document.activeElement===document.querySelector(s)", sel), '停下來之後游標跳掉'


for _nm, _t, _s, _p in (
    ('款式開發搜尋', 'dev', '#dvQ', None),
    ('打樣單搜尋', 'sheets', '#shlQ', None),
    ('款式列表搜尋', 'list', '#l_search', None),
    ('新增款式暫名', 'dev', '#dvN_name', 'dvNewOpen()'),
    ('下單卡款號', 'form', '#f_styleNo', None),
    ('打樣單長度', 'dev', '#shLen', "shOpen('d2')"),
    ('進度回報', 'work', '#page-work [data-f="logText"]', "tkOpen='d3';renderWork()"),
):
    check('打字', _nm + '：打字時同事更新資料也不掉字')(functools.partial(typing, t=_t, sel=_s, prep=_p))


@check('打字', '款式列表搜尋：注音選字中不會被打斷')
def _(env):
    pg = env.open()
    tab(pg, 'list')
    pg.click('#l_search')
    cdp = pg.context.new_cdp_session(pg)
    pg.evaluate("window.__el=document.querySelector('#l_search')")
    cdp.send('Input.imeSetComposition', {'text': 'ㄕ', 'selectionStart': 1, 'selectionEnd': 1})
    pg.wait_for_timeout(600)
    assert pg.evaluate("window.__el.isConnected"), '選字選到一半，搜尋框被重畫'


# ---------- 流程 ----------
def step(pg, key):
    return pg.evaluate("k=>{var s=tkFind(k);return s?tkStep(s,tkCalc(s)).code:null}", key)


def act(pg, a, key):
    pg.click('#dvBody [data-a="%s"][data-k="%s"]' % (a, key))
    pg.wait_for_timeout(80)


@check('流程', '一款從新增、打樣、複版、下單到存檔走得完')
def _(env):
    pg = env.open()
    tab(pg, 'dev')
    pg.click('[data-a="dvNewOpen"]')
    pg.fill('#dvN_name', '自動檢查款')
    pg.click('[data-m="create"]')
    key = pg.evaluate("Object.keys(TK.styles).filter(function(k){return TK.styles[k].name==='自動檢查款'})[0]")
    assert key, '新增後找不到這款'
    assert step(pg, key) == 'sampleSend', '新款沒有停在未發樣'
    pg.click('#dvBody .dv-btn[data-a="sheet"][data-k="%s"]' % key)
    pg.wait_for_timeout(150)
    pg.click('#shSentBtn')
    assert step(pg, key) == 'sampleGet', '標記已發樣後沒有進到打樣中'
    pg.click('[data-sh="back"]')
    pg.wait_for_timeout(100)
    assert pg.evaluate("currentTab") == 'dev', '打樣單返回後沒有回到款式開發'
    act(pg, 'sampleGot', key)
    assert step(pg, key) == 'confirm', '收到樣衣後沒有進到確認'
    pg.click('#dvBody [data-a="ask"][data-q="rework"][data-k="%s"]' % key)
    pg.click('#dvBody [data-a="pick"][data-n="7"]')
    pg.wait_for_timeout(80)
    assert step(pg, key) == 'reworkGet', '要複版後沒有進到複版中'
    act(pg, 'reworkGot', key)
    act(pg, 'confirm', key)
    assert step(pg, key) == 'order', '確認後沒有進到待下單'
    act(pg, 'dvOrder', key)
    pg.select_option('#dvPdPick', 'tk1')
    act(pg, 'dvOrderGo', key)
    assert pg.evaluate("currentTab") == 'form' and pg.input_value('#f_period') == 'tk1', '沒有帶著檔期轉到下單卡'
    pg.fill('#f_styleNo', 'TW9999')
    pg.select_option('#f_category', 'T恤')
    pg.evaluate("formRows=[{color:'白色',size:'L',orderQty:30,alloc:{},web:10}];renderDetail()")
    pg.click('#saveItem')
    pg.wait_for_timeout(100)
    r = pg.evaluate("k=>{var s=TK.styles[k],it=ITEMS[s.itemId];return it&&[it.styleNo,itemOrderTotal(it),itemAllocTotalCfg(it)]}", key)
    assert r == ['TW9999', 30, 10], '下單卡沒有正確存檔或沒有連回這款：%s' % r
    assert step(pg, key) == 'ship', '下單後沒有進到追大貨'
    no_errors(pg)


@check('流程', '放棄的款會留存，也撿得回來')
def _(env):
    pg = env.open()
    tab(pg, 'dev')
    act(pg, 'dvMenu', 'd6')
    act(pg, 'dvDrop', 'd6')
    assert pg.evaluate("!!(TK.styles.d6&&TK.styles.d6.dropped)"), '放棄後資料不見或沒有標記'
    assert step(pg, 'd6') is None, '放棄的款還在追蹤裡'
    pg.select_option('#dvPidSel', 'dropped')
    act(pg, 'dvRestore', 'd6')
    assert step(pg, 'd6') == 'sampleSend', '撿回後沒有回到看板'


@check('流程', '沒排檔期的款也會出現在工作台')
def _(env):
    pg = env.open()
    assert pg.evaluate("tkFollow().some(function(f){return f.s&&f.s.key==='d7'})"), '沒排檔期但已發樣的款沒有被追蹤'


@check('流程', '下單卡編輯後存檔，內容不會少')
def _(env):
    pg = env.open()
    lost = pg.evaluate("""()=>{var a=JSON.parse(JSON.stringify(ITEMS.tki1));editItem('tki1');saveItem();var b=ITEMS.tki1;
      return Object.keys(a).filter(function(k){return JSON.stringify(a[k])!==JSON.stringify(b[k])&&['updatedAt','images','colorImages','measurements','rows'].indexOf(k)<0;})
      .concat(itemOrderTotal(a)!==itemOrderTotal(b)?['訂購數']:[],itemAllocTotalCfg(a)!==itemAllocTotalCfg(b)?['配貨數']:[]);}""")
    assert not lost, '存檔後改變的欄位：' + '、'.join(lost)


# ---------- 日期 ----------
@check('日期', '期限推算正確（固定日期核對）')
def _(env):
    pg = env.open()
    r = pg.evaluate("""()=>{PERIODS.zz={month:'2027-03',name:'3/16檔',date:'2027-03-16'};TK.cfg={};TK.periods={};
      var c=tkCfg(),x=tkCalc({periodId:'zz',kind:'cloth',vendor:''});x.c=c;return x;}""")
    c = r['c']
    from datetime import date, timedelta
    d = lambda s: date.fromisoformat(s)
    arrive = date(2027, 3, 11)  # 上架 3/16（二），前一週週四
    ship = arrive - timedelta(c['sea'])
    order = ship - timedelta(c['prod']['cloth'])
    conf = order - timedelta(c['confirmLead'])
    got = conf - timedelta(c['rounds'] * (c['rework'] + c['sampleShip']))
    send = got - timedelta(c['sampleDefault'] + c['sampleShip'])
    for n, k, v in (('最晚到倉', 'arrive', arrive), ('最後出貨', 'shipBy', ship), ('最晚下單', 'orderBy', order),
                    ('最晚確定', 'confirmBy', conf), ('最晚收樣', 'sampleGetBy', got), ('最晚發樣', 'sampleSendBy', send)):
        if k == 'arrive':
            assert d(r[k]).weekday() == 3 and 0 < (date(2027, 3, 16) - d(r[k])).days <= 7, '最晚到倉不是前一週週四：' + r[k]
            assert d(r[k]) == v, '%s 應為 %s，算成 %s' % (n, v, r[k])
        else:
            assert d(r[k]) == v, '%s 應為 %s，算成 %s' % (n, v, r[k])


# ---------- 規則 ----------
@check('規則', '門市獨賣不會提醒寄拍照樣')
def _(env):
    pg = env.open()
    r = pg.evaluate("""()=>{dbUpdate(ROOT+'/periods/tk1',{kind:'excl'});
      return tkFollow().filter(function(f){return f.type==='photo'&&f.s.periodId==='tk1'}).length;}""")
    assert r == 0, '還有 %d 款在提醒' % r


@check('規則', '門市獨賣不能配官網')
def _(env):
    pg = env.open()
    tab(pg, 'form')
    pg.select_option('#f_period', 'p3')
    pg.wait_for_timeout(80)
    assert pg.evaluate("formIsExcl()&&!document.getElementById('exclHint').hidden"), '沒有出現門市獨賣的鎖定提示'
    assert pg.evaluate("[].every.call(document.querySelectorAll('#detailBody [data-f=\"web\"]'),function(x){return x.disabled||x.readOnly})"), '官網欄位還能填'


# ---------- 打樣單 ----------
@check('打樣單', '新打樣單預設 4L，復原與重做正常')
def _(env):
    pg = env.open()
    pg.evaluate("shOpen('d6')")
    pg.wait_for_timeout(200)
    assert pg.evaluate("shMeta().f.size") == '4L', '預設尺寸不是 4L'
    n = pg.evaluate("Object.keys(bdItems).length")
    pg.click('#btnText')
    pg.wait_for_timeout(100)
    pg.keyboard.press('Escape')
    pg.evaluate("document.activeElement&&document.activeElement.blur()")
    assert pg.evaluate("Object.keys(bdItems).length") == n + 1, '加文字沒有反應'
    pg.keyboard.press('Control+z')
    assert pg.evaluate("Object.keys(bdItems).length") == n, 'Ctrl+Z 沒有復原'
    pg.keyboard.press('Control+Shift+z')
    assert pg.evaluate("Object.keys(bdItems).length") == n + 1, '重做沒有反應'
    no_errors(pg)


@check('打樣單', '匯出圖片下載得到')
def _(env):
    if not NM:
        raise Skip('沒有設定 VV_NODE_MODULES')
    pg = env.open()
    pg.evaluate("shOpen('d6')")
    pg.wait_for_timeout(200)
    with pg.expect_download(timeout=20000) as d:
        pg.click('[data-sh="export"]')
    assert d.value.suggested_filename.endswith('.jpg'), '檔名不對'
    assert os.path.getsize(d.value.path()) > 5000, '圖片幾乎是空的'


def main():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=os.path.dirname(PAGE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ok = fail = skip = 0
    with sync_playwright() as p:
        exe = os.environ.get('VV_CHROME')
        b = p.chromium.launch(**({'executable_path': exe} if exe else {}))
        env, last = Env(b, 'http://127.0.0.1:%d' % srv.server_port), None
        for g, n, fn in CHECKS:
            if g != last:
                print('\n[%s]' % g)
                last = g
            try:
                fn(env)
                ok += 1
                print('  通過    ' + n)
            except Skip as e:
                skip += 1
                print('  沒驗到  %s（%s）' % (n, e))
            except AssertionError as e:
                fail += 1
                print('  不通過  %s\n          %s' % (n, e))
            except Exception as e:
                fail += 1
                print('  不通過  %s\n          檢查中斷：%s' % (n, str(e).split('\n')[0]))
                if os.environ.get('VV_DEBUG'):
                    traceback.print_exc()
            for c in b.contexts:
                c.close()
        b.close()
    print('\n通過 %d、不通過 %d、沒驗到 %d' % (ok, fail, skip))
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
