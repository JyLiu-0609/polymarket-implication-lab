"""Render a local, database-free Orbit view. All external text is inert."""
from base64 import b64encode
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import json
from string import Template

from .coverage import sector
from .observation_window import PRICED
from .util import RESOURCES, epoch

ZONE = timezone(timedelta(hours=8))
REASONS = {
    'stale_book':'报价过旧', 'asynchronous_books':'两腿不同步', 'waiting_for_depth':'等待盘口',
    'stale_metadata':'市场资料过期', 'request_latency_exceeded':'请求超时限',
    'orderbook_unavailable':'缺少盘口', 'empty_ask_book':'无卖盘',
    'no_positive_size':'有价，收益未达标', 'positive_conditional_quote':'记录标为条件正价',
    'no_feasible_size:below_minimum_cash':'低于最低金额',
    'no_feasible_size:below_minimum_cash,over_budget':'金额与预算冲突',
    'no_feasible_size:':'没有合规仓位','over_budget':'超出资金上限','below_minimum_cash':'低于最低金额',
    'insufficient_ask_depth':'卖盘深度不足','below_minimum_shares':'不足最低份额',
    'invalid_rest_source':'原始卖盘来源或字段不完整','invalid_book_timestamps':'原始时间无效',
    'exchange_regressed':'交易所时间倒退','ambiguous_exchange_time':'时间未变但卖盘不同',
    'overlapping_receipts':'两次收数重叠','different_published_tick':'记录的采用时点与首次有价时点不同',
    'above_share_limit':'超出份额上限','invalid_share_precision_or_quantity':'不符合份额步长',
}
CAUSES = {'empty':'无卖盘','shares':'最低份额不足','cash':'最低金额不足',
          'budget':'超过预算','dust':'不足一个份额步长'}
STAGES = {'priced':'补价成功','barrier':'同步后受阻','no_sync':'未见同步','other':'跟踪范围外'}


def esc(value):
    return escape(str(value), quote=True)


def clock(t):
    return datetime.fromtimestamp(epoch(t),ZONE).strftime('%m-%d %H:%M:%S')


def label(status):
    return REASONS.get(status,status)


SECTORS = dict(sports='体育', crypto='加密', rates='宏观', geopolitics='地缘',
               politics='政治', technology='科技', business='商业', energy='能源',
               entertainment='娱乐', unknown='领域未知', cross_domain='跨领域')


def coverage_keys(a, b):
    """One request may repeat a market pair. Ambiguous event membership stays unknown."""
    left, right = sector(a), sector(b)
    label = left if left == right else ('unknown' if 'unknown' in (left,right) else 'cross_domain')
    pair = sorted(str(m['id']) for m in (a,b))
    ids = []
    for m in (a,b):
        rows = m.get('events') or []
        if len(rows)!=1 or not str(rows[0].get('id') or '').strip():
            return label,pair,None
        ids.append(str(rows[0]['id']).strip())
    return label,pair,sorted(set(ids))


def rule(m, side):
    events = '、'.join(f"{esc(e.get('title') or '无标题')} · {esc(e.get('id') or '编号缺失')}"
                      for e in m.get('events') or []) or '缺失'
    return (f'<details class="rule"><summary>{side} · 市场 {esc(m["id"])} · 查看规则</summary>'
            f'<p>{esc(m["description"])}</p>来源 · {esc(m.get("resolutionSource") or "未列出")}'
            f'<br>事件 · {events}<br>截止 · {esc(m.get("endDate","未知"))} · {esc(m.get("conditionId",""))}</details>')


def sizes(n, values):
    rows=[]
    for v in values:
        if 'reason' in v:
            cells=f'<td colspan="4">{esc(label(v["reason"]))}</td>'
        else:
            cells=''.join(f'<td>{esc(v[k])}</td>' for k in ('spend','fees','reserve','capital'))
        rows.append(f'<tr><th>{v["quantity"]} 份</th>{cells}</tr>')
    return (f'<div class="sizes" data-point="{n}" hidden><b>历史仓位试算 · 第 {n} 次</b>'
            '<small> 同一卖盘，单位为美元。试算不增加有效报价数。</small>'
            '<div class="scroll"><table><thead><tr><th>配对量</th><th>含费支出</th><th>其中费用</th>'
            '<th>风险预留</th><th>资金占用</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></div>')


def strip(ticks, entry, prices, scenarios):
    if not entry['observations']:
        return '<p>本请求没有可核对的跟踪时点。</p>'
    buttons = []
    controls = []
    for n,status in enumerate(entry['observations'],1):
        parts = [f'第 {n} 次',clock(ticks[n-1]['at']),label(status)]
        point = prices.get((entry['id'],n))
        tone = 'muted'
        if status=='stale_book':
            tone='old'
        elif status=='asynchronous_books':
            tone='skew'
        elif point:
            tone='priced'
            controls.append(sizes(n,scenarios[entry['id'],n]))
            parts.extend([f'{point["quantity"]} 份',f'含费用支出 ${point["spend"]}',
                          f'两腿费用 ${point["fee_a"]} / ${point["fee_b"]}',
                          f'含预留占用 ${point["capital"]}'])
        elif status in PRICED:
            parts.append('仅历史记录，未复算金额')
        elif status=='empty_ask_book' or status.startswith('no_feasible_size:'):
            tone='limit'
        title = esc(' · '.join(parts))
        buttons.append(f'<button class="{tone}" title="{title}" aria-label="{title}">{n}</button>')
    return ('<div class="points">'+''.join(buttons)+'</div>'
            '<output aria-live="polite">选择时点查看记录。绿色可查看已复算的支出与费用。</output>'
            + ''.join(controls))


COST_LABELS = dict(changed='总成本变化',same='两腿成本均未变',offset='两腿变化抵消',unknown='不可比较')


def cost_panel(c):
    if c is None:
        return ''
    heading = f'首次补价 · 第 {c["tick"]} 次 · {esc(c["quantity"])} 份'
    if c['state']=='unknown':
        leg = {'a':'NO(A) · ','b':'YES(B) · '}.get(c.get('leg'),'')
        return (f'<section class="comparison"><b>{heading}</b><p>旧卖盘不可用于定价。'
                f'无法比较同量成本 · {leg}{esc(label(c["reason"]))}</p></section>')

    def legs(flags):
        return ', '.join([s for s,x in zip(('A','B'),flags) if x]) or '无'

    delta = c['delta']
    direction = ('增加' if delta>0 else '减少')+f' ${abs(delta)}' if delta else COST_LABELS[c['state']]
    rows = []
    for side,before,after,change in zip(('NO(A)','YES(B)'),c['old_levels'],c['new_levels'],c['legs'],strict=True):
        def path(levels):
            return ' + '.join(f'{esc(v["shares"])} × ${esc(v["price"])}' for v in levels)
        rows.append(f'<div><b>{side} · 含费变化 {change:+f} 美元</b><br>初始 {path(before)}'
                    f'<br>补价 {path(after)}</div>')
    return f"""<section class="comparison"><b>{heading} · {direction}</b>
<p>初始卖盘 ${c['before']}（含费 ${c['before_fees']}） → 补价 ${c['after']}（含费 ${c['after_fees']}）</p>
<small>旧卖盘不可用于定价。初始两腿收齐后 {c['elapsed']:.3f} 秒首次补价。
交易所时间推进 {legs(c['advanced'])} · 最优卖价变化 {legs(c['top_changed'])} · 卖盘变化 {legs(c['depth_changed'])}</small>
<details class="levels"><summary>逐腿核查 · 份额 × 卖价</summary>{''.join(rows)}</details></section>"""


def case(item, entry, prices, blocks, keys):
    s = item['source']
    cid = entry['id']
    a,b = [s['markets'][entry[x]] for x in 'ab']
    why = label(entry['initial'])
    result = (entry.get('diagnosis') or {}).get('stage')
    stage = ('other' if cid not in item['pairs'] else
             'barrier' if result=='synchronized_unpriced' else result)
    rest = item['clocks'][cid]
    visit = 'first' if item['visits'][cid] else 'repeat'
    line = ['首次取价' if visit=='first' else '回访','初始记录 · '+why]
    if rest:
        if rest['request'] is not None:
            line.append(f'最长请求 {rest["request"]:.3f} 秒（上限 {rest["latency_limit"]} 秒）')
        line.append(f'交易所时差 {rest["exchange"]:.3f} 秒')
        line.append(f'本机接收时差 {rest["arrival"]:.3f} 秒')
        if rest['age_stage']=='before_request':
            line.append('发出请求时已经超龄')
    else:
        line.append('原始请求时间证据不足')
    move = item['moves'].get(cid)
    if move:
        u,v = move['updates']
        x,y = move['changes']
        line.append(f"可比区间 {move['intervals']} / 29 · 两腿按 A / B 排列")
        line.append(f"盘口更新 {u} / {v} 帧 · 其中卖盘变动 {x} / {y} 帧")
    elif cid in item['pairs']:
        line.append('无可比区间，卖盘变动未知')
    if cid in blocks:
        x=blocks[cid]
        line.append(f'第 {x["tick"]} 次首次同步 · {CAUSES[x["cause"]]}')
        line.append(f'共同份额上限 {x["quantity_cap"]}')
        if x['capital'] is not None:
            line.append(f'最小合规仓位占用 ${x["capital"]}（预算 ${x["budget"]}）')
    if stage=='other':
        line.append('不属于初始时效拦截后有跟踪的样本，未核算初始定价')
    slow = 'yes' if rest and rest['slow_legs'] else 'no'
    comparison = item['comparisons'].get(cid)
    cost = comparison['state'] if comparison else ''
    initial = 'yes' if entry['initial'] in PRICED else 'no'
    final = 'yes' if entry['final'] in PRICED else 'no'
    label_key, pair, events = keys
    return f"""<details class="case" data-stage="{stage}" data-slow="{slow}" data-sector="{esc(label_key)}"
data-initial-priced="{initial}" data-final-priced="{final}" data-visit="{visit}" data-cost="{cost}" data-pair="{esc(json.dumps(pair))}" data-events="{esc(json.dumps(events))}">
<summary><time>{clock(s['summary']['at'])}</time>
<div class="pair"><div><i>A</i>{esc(a['question'])}</div><div><i>B</i>{esc(b['question'])}</div></div>
<div class="reason">{esc(why)}</div><b class="tag {stage}">{STAGES[stage]}</b><span class="arrow">⌄</span></summary>
<div class="body"><p>{esc(' · '.join(line))}</p>
{cost_panel(comparison)}
{strip(s['ticks'],entry,prices,item['scenarios'])}
{rule(a,'NO(A)')}{rule(b,'YES(B)')}
<small>原始轮次 {esc(s['summary']['id'])} · 请求 {esc(cid)} · {esc(entry['initial'])}</small></div></details>"""


def render(report,details):
    rows = []
    totals = Counter()
    sectors = Counter()
    for item in details:
        item = dict(item,visits={c['id']:c['first_quote'] for c in item['source']['run']['candidates']})
        prices = {(p['id'],p['tick']):p for p in item['prices']}
        blocks = {x['id']:x for x in item['barriers']}
        for e in item['entries']:
            markets = item['source']['markets']
            keys = coverage_keys(markets[e['a']],markets[e['b']])
            sectors[keys[0]] += 1
            rows.append(case(item,e,prices,blocks,keys))
        totals.update(requests=len(item['entries']),timed=len(item['pairs']),
                      priced=len({p[0] for p in prices}),blocked=len(blocks))
    records = [r for r in report['rounds'] if r['state']=='replayed']
    missing = [f'{clock(r["at"])} · {esc(r["reason"])}' for r in report['rounds'] if r['state']=='unknown']
    notice = ('<aside>以下轮次证据不足，所有数字仅统计可复算轮次。'+' / '.join(missing)+'</aside>'
              if missing else '')
    if not records:
        notice += '<aside>没有可复算的轮次。请保留原始缺失记录。</aside>'
    initial = sum(r['initial'].get(code,0) for r in records for code in PRICED)
    final = sum(r['recorded_valid'] for r in records)
    positives = sum(e['final']==PRICED[1] for item in details for e in item['entries'])
    if records:
        notice += (f'<p class="note">原记录中，初始有价 <b>{initial}</b> 次，跟踪后合计有价 <b>{final}</b> 次，'
                   f'达到条件收益门槛 <b>{positives}</b> 次。请求超时限可与其他分类重叠。</p>')
    misses = [item['moves'].get(e['id']) for item in details for e in item['entries']
              if e['id'] in item['pairs'] and (e.get('diagnosis') or {}).get('stage')=='no_sync']
    if misses:
        comparable = [m for m in misses if m]
        both = sum(all(m['changes']) for m in comparable)
        one = sum(any(m['changes']) and not all(m['changes']) for m in comparable)
        if comparable:
            notice += (f'<p class="note">未见同步的 {len(misses)} 次中，按可比区间统计，'
                       f'双腿卖盘均变动 {both} 次，单腿变动 {one} 次，'
                       f'均未变动 {len(comparable)-both-one} 次，缺证 {len(misses)-len(comparable)} 次。</p>')
        else:
            notice += '<p class="note">未见同步的请求均无可比区间，卖盘变动未知。</p>'
    n, t, p, b = [totals[key] for key in ('requests','timed','priced','blocked')]
    counts = dict(all=n,priced=p,barrier=b,no_sync=t-p-b,other=n-t,
                  slow=sum(r['rest'].get('over_latency',0) for r in records))
    names = dict(all='全部',**STAGES,slow='请求超时限')
    if p:
        costs = sum((Counter(r['recovery_cost']) for r in records),Counter())
        counts.update({k:costs[k] for k in COST_LABELS if costs[k] or k!='offset'})
        names.update(COST_LABELS)
        notice += (f'<p class="note">同量比较仅限首次补价的 {p} 次请求，其中 {p-costs["unknown"]} 次可比。'
                   '按补价数量回看初始卖盘，含费支出不含预留。旧卖盘不可用于定价，成本差不代表收益。</p>')
    filters = ''.join(f'<button data-key="{k}" aria-pressed="{str(k=="all").lower()}">{names[k]} <span>{v}</span></button>'
                      for k,v in counts.items()) if records else ''
    options = ''.join(f'<option value="{esc(k)}">{esc(SECTORS.get(k,k))} · {v}</option>'
                      for k,v in sectors.most_common())
    repeat = sum(r['repeat'] for r in records)
    first = sum(r['first'] for r in records)
    observed = sum(r['covered'] for r in records)
    cards = [(n,'请求',f'{first} 次首次取价 · {repeat} 次回访'),(t,'补价跟踪','初始过旧或不同步'),
             (p,'补价成功',f'{sum(r["price_points"] for r in records)} 个时点复算成本'),
             (f'{observed:.1f} s','连接覆盖',f'可核查轮次申请 {60*len(records)} 秒')]
    stats = ''.join(f'<div>{title}<strong>{value}</strong><small>{caption}</small></div>'
                    for value,title,caption in cards) if records else ''
    script = (RESOURCES/'follow_reader.js').read_text(encoding='utf-8')
    template = Template((RESOURCES/'follow_reader.html').read_text(encoding='utf-8'))
    return template.substitute(script=script,integrity=b64encode(sha256(script.encode()).digest()).decode(),
        count=len(records),notice=notice,stats=stats,filters=filters,options=options,rows=''.join(rows),
        start=clock(report['rounds'][0]['at']),end=clock(report['rounds'][-1]['at']),
        pin=esc(report['sha256']))
